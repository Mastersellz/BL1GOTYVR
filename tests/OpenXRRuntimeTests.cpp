// Exercise the real OpenXRContext with a deterministic in-process runtime.
// No loader, headset, game process, registry writes or INI access is involved.
#include "../src/xr/OpenXRContext.hpp"
#include "../src/input/XRInput.hpp"
#include "../src/config/Config.hpp"
#include "../src/render/HudBlitter.hpp"
#include <wrl/client.h>
#include <cstdio>
#include <cmath>
#include <cstring>
#include <map>
#include <memory>
#include <stdexcept>
#include <string>
#include <vector>

using Microsoft::WRL::ComPtr;
using bl1gotyvr::xr::OpenXRContext;
static void Check(bool value, const char* message) {
    if (!value) throw std::runtime_error(message);
}
namespace bl1gotyvr {
void Log(const char*, ...) {}
namespace config {
Settings& Get() { static Settings settings; return settings; }
}
namespace input {
XRInput& XRInput::Instance() { static XRInput input; return input; }
bool XRInput::Initialize(XrInstance, XrSession, XrSpace, bool) { return true; }
void XRInput::Shutdown() {}
void XRInput::LogCurrentInteractionProfiles() const {}
}
}

namespace {
template<typename T> T Handle(uintptr_t n) { return reinterpret_cast<T>(n); }
struct Images {
    ComPtr<ID3D11Texture2D> texture;
    bool acquired = false, waited = false, released = false;
};
struct Runtime {
    std::string name = "SteamVR/OpenXR";
    uint32_t maxLayers = 3, viewCount = 2, layers = 0;
    DXGI_FORMAT format = DXGI_FORMAT_R8G8B8A8_UNORM;
    XrResult extensionResult = XR_SUCCESS, imageWaitResult = XR_SUCCESS;
    XrResult frameBeginResult = XR_SUCCESS;
    XrSessionState event = XR_SESSION_STATE_READY;
    bool running = false, waitPending = false, frameActive = false;
    bool shouldRender = true;
    bool stoppingSeen = false;
    unsigned endSessions = 0, frameNumber = 0;
    unsigned imageWaitTimeouts = 0;
    LUID luid = {};
    float poseShift = 0;
    float poseYaw = 0;
    bool referenceChangePending = false;
    XrTime referenceChangeTime = 0;
    std::vector<XrCompositionLayerQuad> quads;
    XrPosef submittedPose[2] = {};
    ID3D11Device* device = nullptr;
    uintptr_t nextSwapchain = 100;
    std::map<XrSwapchain, std::unique_ptr<Images>> images;
} runtime;

XrResult XRAPI_CALL Requirements(XrInstance, XrSystemId,
                                 XrGraphicsRequirementsD3D11KHR* reqs) {
    reqs->adapterLuid = runtime.luid;
    reqs->minFeatureLevel = D3D_FEATURE_LEVEL_11_0;
    return XR_SUCCESS;
}
struct EnvironmentOverride {
    std::wstring old;
    bool existed = false;
    EnvironmentOverride() {
        wchar_t buffer[32768] = {};
        const DWORD size = GetEnvironmentVariableW(L"XR_RUNTIME_JSON", buffer, 32768);
        existed = size > 0;
        old = buffer;
        // Intentionally contradict VDXR's instance properties: these must win.
        SetEnvironmentVariableW(L"XR_RUNTIME_JSON", L"C:\\SteamVR\\steamxr_win64.json");
    }
    ~EnvironmentOverride() {
        SetEnvironmentVariableW(L"XR_RUNTIME_JSON", existed ? old.c_str() : nullptr);
    }
};
}

extern "C" {
XRAPI_ATTR XrResult XRAPI_CALL xrEnumerateInstanceExtensionProperties(
    const char*, uint32_t capacity, uint32_t* count, XrExtensionProperties* exts) {
    if (XR_FAILED(runtime.extensionResult)) return runtime.extensionResult;
    *count = 1;
    if (capacity) strcpy_s(exts[0].extensionName, XR_KHR_D3D11_ENABLE_EXTENSION_NAME);
    return XR_SUCCESS;
}
XRAPI_ATTR XrResult XRAPI_CALL xrCreateInstance(const XrInstanceCreateInfo*, XrInstance* instance) {
    *instance = Handle<XrInstance>(1); return XR_SUCCESS;
}
XRAPI_ATTR XrResult XRAPI_CALL xrDestroyInstance(XrInstance) { return XR_SUCCESS; }
XRAPI_ATTR XrResult XRAPI_CALL xrGetInstanceProperties(XrInstance, XrInstanceProperties* props) {
    strcpy_s(props->runtimeName, runtime.name.c_str());
    props->runtimeVersion = XR_MAKE_VERSION(1, 0, 0); return XR_SUCCESS;
}
XRAPI_ATTR XrResult XRAPI_CALL xrGetInstanceProcAddr(XrInstance, const char* name, PFN_xrVoidFunction* fn) {
    *fn = strcmp(name, "xrGetD3D11GraphicsRequirementsKHR") == 0
        ? reinterpret_cast<PFN_xrVoidFunction>(Requirements) : nullptr;
    return *fn ? XR_SUCCESS : XR_ERROR_FUNCTION_UNSUPPORTED;
}
XRAPI_ATTR XrResult XRAPI_CALL xrGetSystem(XrInstance, const XrSystemGetInfo*, XrSystemId* system) {
    *system = 1; return XR_SUCCESS;
}
XRAPI_ATTR XrResult XRAPI_CALL xrGetSystemProperties(XrInstance, XrSystemId, XrSystemProperties* props) {
    props->graphicsProperties = {512, 512, runtime.maxLayers}; return XR_SUCCESS;
}
XRAPI_ATTR XrResult XRAPI_CALL xrCreateSession(XrInstance, const XrSessionCreateInfo*, XrSession* session) {
    *session = Handle<XrSession>(2); return XR_SUCCESS;
}
XRAPI_ATTR XrResult XRAPI_CALL xrDestroySession(XrSession) {
    // Destruction also ends a session that never received STOPPING (recovery).
    runtime.running = runtime.waitPending = runtime.frameActive = false;
    return XR_SUCCESS;
}
XRAPI_ATTR XrResult XRAPI_CALL xrBeginSession(XrSession, const XrSessionBeginInfo*) {
    Check(!runtime.running, "duplicate begin session");
    runtime.running = true; return XR_SUCCESS;
}
XRAPI_ATTR XrResult XRAPI_CALL xrEndSession(XrSession) {
    Check(runtime.stoppingSeen && !runtime.frameActive,
          "session ended before STOPPING/frame completion");
    ++runtime.endSessions; runtime.running = false; return XR_SUCCESS;
}
XRAPI_ATTR XrResult XRAPI_CALL xrRequestExitSession(XrSession) { return XR_SUCCESS; }
XRAPI_ATTR XrResult XRAPI_CALL xrCreateReferenceSpace(XrSession, const XrReferenceSpaceCreateInfo* info, XrSpace* space) {
    *space = Handle<XrSpace>(info->referenceSpaceType + 10); return XR_SUCCESS;
}
XRAPI_ATTR XrResult XRAPI_CALL xrDestroySpace(XrSpace) { return XR_SUCCESS; }
XRAPI_ATTR XrResult XRAPI_CALL xrEnumerateViewConfigurations(XrInstance, XrSystemId,
    uint32_t capacity, uint32_t* count, XrViewConfigurationType* types) {
    *count = 1;
    if (capacity) types[0] = XR_VIEW_CONFIGURATION_TYPE_PRIMARY_STEREO;
    return XR_SUCCESS;
}
XRAPI_ATTR XrResult XRAPI_CALL xrEnumerateViewConfigurationViews(XrInstance, XrSystemId,
    XrViewConfigurationType, uint32_t capacity, uint32_t* count, XrViewConfigurationView* views) {
    *count = 2;
    if (capacity) for (int i = 0; i < 2; ++i) {
        views[i].recommendedImageRectWidth = views[i].recommendedImageRectHeight = 64;
        views[i].maxImageRectWidth = views[i].maxImageRectHeight = 512;
        views[i].recommendedSwapchainSampleCount = views[i].maxSwapchainSampleCount = 1;
    }
    return XR_SUCCESS;
}
XRAPI_ATTR XrResult XRAPI_CALL xrEnumerateSwapchainFormats(XrSession, uint32_t capacity,
    uint32_t* count, int64_t* formats) {
    *count = 1;
    if (capacity) formats[0] = runtime.format;
    return XR_SUCCESS;
}
XRAPI_ATTR XrResult XRAPI_CALL xrCreateSwapchain(XrSession, const XrSwapchainCreateInfo* info, XrSwapchain* swapchain) {
    Check((info->usageFlags & XR_SWAPCHAIN_USAGE_TRANSFER_DST_BIT) != 0,
          "upload swapchain lacks TRANSFER_DST usage");
    auto images = std::make_unique<Images>();
    D3D11_TEXTURE2D_DESC desc = {};
    desc.Width = info->width; desc.Height = info->height;
    // Model the typeless runtime resources used by VDXR/Meta.
    desc.Format = info->format == DXGI_FORMAT_B8G8R8A8_UNORM_SRGB
        ? DXGI_FORMAT_B8G8R8A8_TYPELESS : DXGI_FORMAT_R8G8B8A8_TYPELESS;
    desc.MipLevels = desc.ArraySize = desc.SampleDesc.Count = 1;
    desc.BindFlags = D3D11_BIND_RENDER_TARGET | D3D11_BIND_SHADER_RESOURCE;
    Check(SUCCEEDED(runtime.device->CreateTexture2D(&desc, nullptr, &images->texture)),
          "runtime image allocation");
    *swapchain = Handle<XrSwapchain>(runtime.nextSwapchain++);
    runtime.images.emplace(*swapchain, std::move(images)); return XR_SUCCESS;
}
XRAPI_ATTR XrResult XRAPI_CALL xrDestroySwapchain(XrSwapchain swapchain) {
    runtime.images.erase(swapchain); return XR_SUCCESS;
}
XRAPI_ATTR XrResult XRAPI_CALL xrEnumerateSwapchainImages(XrSwapchain swapchain,
    uint32_t capacity, uint32_t* count, XrSwapchainImageBaseHeader* images) {
    *count = 1;
    if (capacity) reinterpret_cast<XrSwapchainImageD3D11KHR*>(images)[0].texture =
        runtime.images.at(swapchain)->texture.Get();
    return XR_SUCCESS;
}
XRAPI_ATTR XrResult XRAPI_CALL xrAcquireSwapchainImage(XrSwapchain swapchain,
    const XrSwapchainImageAcquireInfo*, uint32_t* index) {
    auto& image = *runtime.images.at(swapchain);
    Check(!image.acquired, "double image acquire");
    image.acquired = true; image.waited = image.released = false;
    *index = 0; return XR_SUCCESS;
}
XRAPI_ATTR XrResult XRAPI_CALL xrWaitSwapchainImage(XrSwapchain swapchain, const XrSwapchainImageWaitInfo*) {
    auto& image = *runtime.images.at(swapchain);
    Check(image.acquired, "image wait without acquire");
    if (runtime.imageWaitTimeouts) {
        --runtime.imageWaitTimeouts;
        return XR_TIMEOUT_EXPIRED;
    }
    image.waited = runtime.imageWaitResult == XR_SUCCESS;
    return runtime.imageWaitResult;
}
XRAPI_ATTR XrResult XRAPI_CALL xrReleaseSwapchainImage(XrSwapchain swapchain, const XrSwapchainImageReleaseInfo*) {
    auto& image = *runtime.images.at(swapchain);
    Check(image.acquired && image.waited, "image release without successful wait");
    image.acquired = false; image.released = true; return XR_SUCCESS;
}
XRAPI_ATTR XrResult XRAPI_CALL xrPollEvent(XrInstance, XrEventDataBuffer* buffer) {
    if (runtime.referenceChangePending) {
        auto* event = reinterpret_cast<XrEventDataReferenceSpaceChangePending*>(buffer);
        event->type = XR_TYPE_EVENT_DATA_REFERENCE_SPACE_CHANGE_PENDING;
        event->session = Handle<XrSession>(2);
        event->referenceSpaceType = XR_REFERENCE_SPACE_TYPE_LOCAL;
        event->changeTime = runtime.referenceChangeTime;
        runtime.referenceChangePending = false;
        return XR_SUCCESS;
    }
    if (runtime.event == XR_SESSION_STATE_UNKNOWN) return XR_EVENT_UNAVAILABLE;
    auto* event = reinterpret_cast<XrEventDataSessionStateChanged*>(buffer);
    event->type = XR_TYPE_EVENT_DATA_SESSION_STATE_CHANGED;
    event->session = Handle<XrSession>(2); event->state = runtime.event;
    if (runtime.event == XR_SESSION_STATE_STOPPING) runtime.stoppingSeen = true;
    runtime.event = XR_SESSION_STATE_UNKNOWN; return XR_SUCCESS;
}
XRAPI_ATTR XrResult XRAPI_CALL xrWaitFrame(XrSession, const XrFrameWaitInfo*, XrFrameState* state) {
    Check(runtime.running && !runtime.waitPending && !runtime.frameActive, "invalid frame wait order");
    runtime.waitPending = true;
    state->predictedDisplayTime = ++runtime.frameNumber * 10000000LL;
    state->predictedDisplayPeriod = 10000000;
    state->shouldRender = runtime.shouldRender ? XR_TRUE : XR_FALSE;
    return XR_SUCCESS;
}
XRAPI_ATTR XrResult XRAPI_CALL xrBeginFrame(XrSession, const XrFrameBeginInfo*) {
    Check(runtime.waitPending && !runtime.frameActive, "begin without wait");
    runtime.waitPending = false; runtime.frameActive = true;
    return runtime.frameBeginResult;
}
XRAPI_ATTR XrResult XRAPI_CALL xrLocateViews(XrSession, const XrViewLocateInfo*,
    XrViewState* state, uint32_t, uint32_t* count, XrView* views) {
    *count = runtime.viewCount;
    state->viewStateFlags = XR_VIEW_STATE_POSITION_VALID_BIT | XR_VIEW_STATE_ORIENTATION_VALID_BIT;
    for (uint32_t i = 0; i < *count; ++i) {
        views[i].pose = {{0, 0, 0, 1}, {i == 0 ? -0.032f : 0.032f, 1.6f, 0}};
        views[i].pose.position.x += runtime.poseShift;
        views[i].pose.orientation = {0, sinf(runtime.poseYaw * .5f), 0, cosf(runtime.poseYaw * .5f)};
        views[i].fov = {-0.8f, 0.8f, 0.9f, -0.7f};
    }
    return XR_SUCCESS;
}
XRAPI_ATTR XrResult XRAPI_CALL xrEndFrame(XrSession, const XrFrameEndInfo* info) {
    Check(runtime.frameActive, "end without begin");
    Check(info->layerCount <= runtime.maxLayers, "layer budget exceeded");
    Check(runtime.shouldRender || info->layerCount == 0, "layers during shouldRender=false");
    runtime.quads.clear();
    if (info->layerCount) {
        const auto& projection = *reinterpret_cast<const XrCompositionLayerProjection*>(info->layers[0]);
        Check(projection.type == XR_TYPE_COMPOSITION_LAYER_PROJECTION && projection.viewCount == 2,
              "missing stereo world projection");
        Check(projection.layerFlags == 0, "world must be opaque");
        for (int eye = 0; eye < 2; ++eye) runtime.submittedPose[eye] = projection.views[eye].pose;
        for (uint32_t i = 1; i < info->layerCount; ++i) {
            const auto& quad = *reinterpret_cast<const XrCompositionLayerQuad*>(info->layers[i]);
            Check(runtime.images.at(quad.subImage.swapchain)->released, "unreleased quad image submitted");
            runtime.quads.push_back(quad);
        }
    }
    runtime.layers = info->layerCount; runtime.frameActive = false; return XR_SUCCESS;
}
} // extern C

static void BeginLocated(OpenXRContext& xr) {
    Check(xr.WaitForFrame() && xr.BeginFrame() && xr.LocateViews(), "frame lifecycle");
}
static void Layers(OpenXRContext& xr, ID3D11Device* device, bool vdxr, uint32_t maxLayers) {
    const bool steam = xr.IsSteamRuntime();
    const bool worldHud = xr.UsesWorldLockedHud();
    const bool steamBaked = xr.UsesSteamBakedHud();
    const bool separateHud = !vdxr && (!steam || worldHud);
    BeginLocated(xr);
    XrView views[2]; float position[3], rotation[4];
    bl1gotyvr::xr::SteamPoseStamp stamp;
    XrTime locatedTime = 0;
    Check(xr.GetPoseSnapshot(position, rotation, views, &stamp, &locatedTime) &&
          locatedTime == xr.GetPredictedDisplayTime() && locatedTime > 0, "located view timestamp");
    Check(!steam ? (!stamp.generation && !stamp.sampleQpc && !stamp.displayTime)
                : (stamp.generation && stamp.sampleQpc > 0 && stamp.displayTime == xr.GetPredictedDisplayTime()),
          "Steam diagnostic timestamps missing or populated on VDXR");
    Check(xr.UsesFinalFrameHud() == (steam && !worldHud && !steamBaked) &&
           xr.WantsHudCapture() == (!steam || worldHud || steamBaked) &&
           xr.CanSubmitHud() == (!steam || worldHud) &&
           xr.ShouldSeparateHud() == separateHud && xr.ShouldBakeHud() == (vdxr || steamBaked),
            "incorrect runtime HUD policy");
    Check(xr.ShouldSubmitCurrentViews() == vdxr, "HUD baking changed Steam's frozen-pose policy");
    D3D11_TEXTURE2D_DESC desc = {};
    desc.Width = desc.Height = 32; desc.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
    desc.MipLevels = desc.ArraySize = desc.SampleDesc.Count = 1;
    desc.BindFlags = D3D11_BIND_SHADER_RESOURCE;
    ComPtr<ID3D11Texture2D> hud;
    const uint32_t transparent[32 * 32] = {};
    D3D11_SUBRESOURCE_DATA initial = {transparent, 32 * sizeof(uint32_t), 0};
    Check(SUCCEEDED(device->CreateTexture2D(&desc, &initial, &hud)), "HUD allocation");
    const size_t imagesBeforeHud = runtime.images.size();
    const bool hudPrepared = !vdxr && xr.PrepareHudTexture(hud.Get(), 7);
    if (steam && !worldHud) Check(runtime.images.size() == imagesBeforeHud, "Steam final-frame mode allocated a HUD swapchain");
    const float dotPosition[3] = {0, 1.6f, -2}, forward[3] = {0, 0, -1};
    const bool reticlePrepared = xr.PrepareReticleAt(dotPosition, forward, 2, 1, 7);
    Check(hudPrepared == separateHud, "HUD preparation");
    Check(reticlePrepared == (maxLayers >= (separateHud ? 3u : 2u)), "incorrect HUD/reticle layer budget");
    Check(xr.EndFrame(true, views, hudPrepared, 7, reticlePrepared, 7), "frame submission");
    const uint32_t expectedLayers = 1u + (separateHud ? 1u : 0u) + (reticlePrepared ? 1u : 0u);
    Check(runtime.layers == expectedLayers, "missing world/HUD/reticle layers");
    // Steam can replay a complete published pair with the same overlays.
    if (steam) {
        runtime.poseShift = 0.05f;
        runtime.poseYaw = .4f;
        BeginLocated(xr);
        bl1gotyvr::xr::SteamPoseStamp liveStamp;
        XrView live[2];
        Check(xr.GetPoseSnapshot(position, rotation, live, &liveStamp), "new Steam snapshot");
        Check(liveStamp.generation > stamp.generation && liveStamp.displayTime > stamp.displayTime,
              "pose stamp was not published atomically with new views");
        // The final-frame escape cannot resurrect a HUD; separated mode replays it.
        Check(xr.EndFrame(true, views, true, 7, reticlePrepared, 7), "Steam replay");
        Check(runtime.layers == expectedLayers, "Steam lost matching overlay policy on replay");
        Check(runtime.submittedPose[0].position.x == views[0].pose.position.x &&
              runtime.submittedPose[0].position.x != live[0].pose.position.x,
               "frozen image relabeled with a newer live pose");
        Check(runtime.submittedPose[0].orientation.y == views[0].pose.orientation.y &&
              runtime.submittedPose[0].orientation.y != live[0].pose.orientation.y,
              "baked HUD relabeled frozen projection with live head yaw");
    }
    // A failed/partial locate must not leave Steam's previous pose valid.
    Check(xr.WaitForFrame(), "invalid-view frame wait");
    XrTime retainedTime = 0;
    Check(xr.GetPoseSnapshot(position, rotation, views, nullptr, &retainedTime) &&
          retainedTime < xr.GetPredictedDisplayTime(), "wait relabeled the existing image prediction");
    Check(xr.BeginFrame(), "invalid-view frame begin");
    runtime.viewCount = 1;
    Check(!xr.LocateViews() && !xr.GetPoseSnapshot(position, rotation, views, &stamp, &retainedTime) &&
          retainedTime == 0, "stale pose/time after partial locate");
    Check(!stamp.generation && !stamp.sampleQpc && !stamp.displayTime, "invalid pose retained diagnostic timing");
    Check(xr.EndFrame(true) && runtime.layers == 0, "invalid views projected");
    runtime.viewCount = 2;
    runtime.shouldRender = false;
    Check(xr.WaitForFrame() && xr.BeginFrame() && xr.EndFrame(true), "non-rendering frame");
    Check(runtime.layers == 0, "shouldRender not honored");
    runtime.shouldRender = true;
    runtime.frameBeginResult = XR_FRAME_DISCARDED;
    BeginLocated(xr);
    Check(xr.EndFrame(false), "discarded begin must still be ended");
}

static void HudPolicyIsolation(OpenXRContext& xr, ID3D11Device* device) {
    auto& settings = bl1gotyvr::config::Get();
    const char* runtimes[] = {"SteamVR/OpenXR", "VirtualDesktop OpenXR",
        "Other OpenXR", "SteamXR", "Meta compatibility mode"};
    for (const char* name : runtimes) {
        runtime.name = name;
        const bool steam = strstr(name, "Steam") != nullptr;
        const bool integrated = strstr(name, "VirtualDesktop") != nullptr ||
            strstr(name, "Meta") != nullptr;
        for (uint32_t budget : {1u, 2u, 3u}) {
            runtime.maxLayers = budget;
            runtime.event = XR_SESSION_STATE_READY;
            runtime.stoppingSeen = false;
            Check(xr.Initialize(device, DXGI_FORMAT_R8G8B8A8_UNORM), "HUD policy initialize");
            for (bool enabled : {false, true}) for (bool debug : {false, true})
            for (bool world : {false, true}) for (bool baked : {false, true}) {
                settings.hud_enabled = enabled;
                settings.debug_force_no_hud_layer = debug;
                settings.steamvr_world_locked_hud = world;
                settings.steamvr_baked_hud = baked;
                const bool steamBaked = steam && baked;
                const bool worldLocked = steam && !baked && world;
                const bool canSubmit = enabled && budget >= 2 && (!steam || (worldLocked && !debug));
                const bool capture = enabled && !debug && (!steam || steamBaked || canSubmit);
                const bool separate = canSubmit && !integrated && !debug;
                const bool bake = capture && (integrated || steamBaked || (!steam && !canSubmit));
                Check(xr.UsesSteamBakedHud() == steamBaked, "Steam baked option leaked into VDXR/other runtimes");
                Check(xr.UsesWorldLockedHud() == worldLocked, "world HUD escaped SteamVR or overrode baked mode");
                Check(xr.UsesFinalFrameHud() == (steam && !separate && !bake), "incorrect final-frame fallback");
                Check(xr.CanSubmitHud() == canSubmit && xr.WantsHudCapture() == capture,
                      "HUD capture depends on wrong runtime/debug setting");
                Check(xr.ShouldSeparateHud() == separate,
                      "non-Steam separate HUD policy changed");
                Check(xr.ShouldBakeHud() == bake,
                       "VDXR/Meta/fallback baking changed or Steam mode selection failed");
                Check(xr.ShouldSubmitCurrentViews() == integrated,
                      "final-frame policy changed rendered-pose ownership");
            }
            settings.hud_enabled = true;
            settings.debug_force_no_hud_layer = false;
            settings.steamvr_world_locked_hud = false;
            settings.steamvr_baked_hud = false;
            BeginLocated(xr);
            XrView rendered[2]; float position[3], rotation[4];
            Check(xr.GetPoseSnapshot(position, rotation, rendered), "HUD policy pose");
            const float dot[3] = {0, 1.6f, -2}, forward[3] = {0, 0, -1};
            const bool reticle = xr.PrepareReticleAt(dot, forward, 2, 1, 41);
            const bool separate = xr.ShouldSeparateHud();
            Check(reticle == (budget >= (separate ? 3u : 2u)), "HUD policy reticle budget");
            Check(xr.EndFrame(true, rendered, true, 41, reticle, 41), "HUD policy submission");
            Check(runtime.layers == (reticle ? 2u : 1u), "unprepared HUD emitted a layer");
            xr.Shutdown();
            Check(!xr.UsesFinalFrameHud() && !xr.UsesSteamBakedHud() && !xr.CanSubmitHud() && !xr.WantsHudCapture() &&
                  !xr.ShouldSeparateHud() && !xr.ShouldBakeHud(), "HUD policy leaked across shutdown");
            Check(runtime.images.empty(), "HUD policy swapchain leak");
        }
    }
}

static void SamePose(const XrPosef& a, const XrPosef& b, const char* message) {
    Check(fabsf(a.position.x-b.position.x)<1.e-5f && fabsf(a.position.y-b.position.y)<1.e-5f &&
          fabsf(a.position.z-b.position.z)<1.e-5f && fabsf(a.orientation.x-b.orientation.x)<1.e-5f &&
          fabsf(a.orientation.y-b.orientation.y)<1.e-5f && fabsf(a.orientation.z-b.orientation.z)<1.e-5f &&
          fabsf(a.orientation.w-b.orientation.w)<1.e-5f, message);
}

static void WorldHud(OpenXRContext& xr, ID3D11Device* device) {
    auto& settings = bl1gotyvr::config::Get();
    Check(xr.UsesWorldLockedHud() && xr.ShouldSeparateHud() && !xr.ShouldBakeHud(), "world HUD policy");
    ComPtr<ID3D11Texture2D> hud;
    D3D11_TEXTURE2D_DESC desc = {};
    desc.Width = desc.Height = 32; desc.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
    desc.MipLevels = desc.ArraySize = desc.SampleDesc.Count = 1;
    desc.BindFlags = D3D11_BIND_SHADER_RESOURCE;
    Check(SUCCEEDED(device->CreateTexture2D(&desc, nullptr, &hud)), "world HUD texture");
    XrView views[2] = {}; float position[3], rotation[4];
    auto locate = [&] {
        BeginLocated(xr);
        Check(xr.GetPoseSnapshot(position, rotation, views), "world HUD view snapshot");
    };
    auto submit = [&](uint64_t pair, XrTime time) {
        Check(xr.PrepareHudTexture(hud.Get(), pair, views, time), "world HUD prepare");
        Check(xr.EndFrame(true, views, true, pair), "world HUD submit");
        Check(runtime.layers == 2 && runtime.quads.size() == 1, "world HUD layer missing");
        Check(runtime.quads[0].space == Handle<XrSpace>(XR_REFERENCE_SPACE_TYPE_LOCAL + 10), "HUD attached to VIEW instead of LOCAL");
        return runtime.quads[0];
    };
    locate();
    const auto first = submit(7, xr.GetPredictedDisplayTime());
    const float apparentWidth = 2 * atanf(first.size.width / (2 * settings.steamvr_hud_distance)) * 57.2957795f;
    Check(fabsf(apparentWidth-35)<.001f && apparentWidth < settings.hud_width_degrees, "world HUD was not smaller");
    Check(fabsf(first.pose.position.x)<1.e-5f && fabsf(first.pose.position.y-1.25f)<1.e-5f &&
          fabsf(first.pose.position.z+2)<1.e-5f, "initial HUD anchor placement");
    runtime.poseShift = .4f; runtime.poseYaw = 1.57079632679f;
    locate();
    auto next = submit(8, xr.GetPredictedDisplayTime());
    SamePose(first.pose, next.pose, "HUD followed head translation or yaw");
    runtime.poseShift = .8f; runtime.poseYaw = -1.57079632679f;
    BeginLocated(xr); // Replay without preparing another image, with a newer live HMD pose.
    Check(xr.EndFrame(true, views, true, 8), "world HUD replay");
    SamePose(first.pose, runtime.quads[0].pose, "replayed HUD followed live head pose");
    desc.Width = desc.Height = 64;
    hud.Reset();
    Check(SUCCEEDED(device->CreateTexture2D(&desc, nullptr, &hud)), "resized HUD texture");
    locate();
    SamePose(first.pose, submit(9, xr.GetPredictedDisplayTime()).pose, "texture resize moved the anchor");
    xr.RequestHudReanchor();
    runtime.poseShift = 1; runtime.poseYaw = 1.57079632679f;
    locate();
    const auto recentered = submit(10, xr.GetPredictedDisplayTime());
    Check(fabsf(recentered.pose.position.x+1)<1.e-5f && fabsf(recentered.pose.position.z)<1.e-5f,
          "explicit recenter did not place HUD in front of new heading");
    const XrTime oldTime = xr.GetPredictedDisplayTime();
    runtime.referenceChangeTime = oldTime + 20000000;
    runtime.referenceChangePending = true;
    runtime.poseShift = 2; runtime.poseYaw = 0;
    locate();
    const XrTime beforeChange = xr.GetPredictedDisplayTime();
    SamePose(recentered.pose, submit(11, beforeChange).pose, "reference change applied before its time");
    locate();
    SamePose(recentered.pose, submit(12, beforeChange).pose, "old rendered pose reset anchor using newer pump time");
    locate();
    const auto changed = submit(13, xr.GetPredictedDisplayTime());
    Check(fabsf(changed.pose.position.x-2)<1.e-5f && fabsf(changed.pose.position.z+2)<1.e-5f,
          "reference change was not applied to a fresh source pose");
    settings.debug_force_no_hud_layer = true;
    Check(xr.UsesFinalFrameHud() && !xr.CanSubmitHud() && !xr.WantsHudCapture() &&
          !xr.ShouldSeparateHud() && !xr.ShouldBakeHud(), "debug escape failed");
    locate();
    Check(!xr.PrepareHudTexture(hud.Get(), 14, views, xr.GetPredictedDisplayTime()), "debug escape allocated/prepared HUD");
    Check(xr.EndFrame(true, views, true, 13) && runtime.layers == 1, "debug escape submitted a HUD");
    settings.debug_force_no_hud_layer = false;
    locate();
    SamePose(changed.pose, submit(15, xr.GetPredictedDisplayTime()).pose, "temporary fallback moved HUD");
    xr.Shutdown();
    runtime.event = XR_SESSION_STATE_READY;
    runtime.poseShift = 3;
    Check(xr.Initialize(device, DXGI_FORMAT_R8G8B8A8_UNORM), "world HUD reinitialize");
    locate();
    const auto restarted = submit(16, xr.GetPredictedDisplayTime());
    Check(fabsf(restarted.pose.position.x-3)<1.e-5f, "HUD anchor survived destroyed session");
}

int main(int argc, char** argv) {
    EnvironmentOverride environment;
    auto& xr = OpenXRContext::Instance();
    try {
        const std::string test = argc > 1 ? argv[1] : "steam";
        const bool vdxr = test == "vdxr";
        const bool other = test == "other" || test == "other_layers";
        bl1gotyvr::config::Get().steamvr_world_locked_hud = test == "world_hud" || test == "world_hud_layers";
        bl1gotyvr::config::Get().steamvr_baked_hud = test == "baked_hud" || test == "baked_hud_layers" || test == "baked_hud_single";
        if (vdxr) runtime.name = "VirtualDesktop OpenXR";
        if (other) runtime.name = "Other OpenXR";
        runtime.maxLayers = test == "baked_hud_single" ? 1u :
            (test == "layers" || test == "other_layers" || test == "world_hud_layers" || test == "baked_hud_layers") ? 2u : 3u;
        if (vdxr) runtime.format = DXGI_FORMAT_B8G8R8A8_UNORM_SRGB;
        ComPtr<ID3D11Device> device;
        ComPtr<ID3D11DeviceContext> context;
        Check(SUCCEEDED(D3D11CreateDevice(nullptr, D3D_DRIVER_TYPE_WARP, nullptr, 0,
            nullptr, 0, D3D11_SDK_VERSION, &device, nullptr, &context)), "WARP device");
        runtime.device = device.Get();
        Check(!xr.Initialize(nullptr, runtime.format), "null device accepted");
        ComPtr<IDXGIDevice> dxgi;
        ComPtr<IDXGIAdapter> adapter;
        DXGI_ADAPTER_DESC adapterDesc = {};
        Check(SUCCEEDED(device.As(&dxgi)) && SUCCEEDED(dxgi->GetAdapter(&adapter)) &&
              SUCCEEDED(adapter->GetDesc(&adapterDesc)), "WARP LUID");
        runtime.luid = adapterDesc.AdapterLuid;
        if (test == "hud_policy") {
            HudPolicyIsolation(xr, device.Get());
        } else if (test == "formats") {
            runtime.format = DXGI_FORMAT_D32_FLOAT;
            Check(!xr.Initialize(device.Get(), DXGI_FORMAT_R8G8B8A8_UNORM), "unsupported format accepted");
            runtime.format = DXGI_FORMAT_R8G8B8A8_UNORM;
            runtime.extensionResult = XR_ERROR_RUNTIME_FAILURE;
            Check(!xr.Initialize(device.Get(), runtime.format), "failed extension enumeration accepted");
        } else {
            Check(xr.Initialize(device.Get(), DXGI_FORMAT_R8G8B8A8_UNORM), "runtime initialize");
            Check(xr.IsSteamRuntime() == (!vdxr && !other), "path hint overrode actual runtime");
            if (test == "loss") {
                BeginLocated(xr);
                Check(xr.EndFrame(false), "empty frame");
                auto swapchain = xr.GetLeftEye().swapchain;
                uint32_t index;
                XrSwapchainImageAcquireInfo acquire = {XR_TYPE_SWAPCHAIN_IMAGE_ACQUIRE_INFO};
                xrAcquireSwapchainImage(swapchain, &acquire, &index);
                runtime.imageWaitTimeouts = 2;
                Check(xr.WaitForSwapchainImage(swapchain, "timeout retry") && !xr.NeedsRecovery(),
                      "timeout slices were treated as image readiness or fatal loss");
                Check(runtime.imageWaitTimeouts == 0, "timeout retry did not wait again");
                XrSwapchainImageReleaseInfo release = {XR_TYPE_SWAPCHAIN_IMAGE_RELEASE_INFO};
                xrReleaseSwapchainImage(swapchain, &release);
                xrAcquireSwapchainImage(swapchain, &acquire, &index);
                runtime.imageWaitResult = XR_SESSION_LOSS_PENDING;
                Check(!xr.WaitForSwapchainImage(swapchain, "loss test") && xr.NeedsRecovery(),
                      "session loss treated as wait success");
            } else {
                if (test == "world_hud") WorldHud(xr, device.Get());
                else Layers(xr, device.Get(), vdxr, runtime.maxLayers);
                runtime.event = XR_SESSION_STATE_STOPPING;
                xr.PollSessionEvents();
                Check(xr.NeedsRecovery() && !xr.WaitForFrame(), "STOPPING failed to stop frames");
            }
        }
        xr.Shutdown();
        Check(!xr.ShouldRender() && !xr.HasLocatedViews(), "shutdown retained frame/pose state");
        Check(runtime.images.empty(), "runtime image leak");
        if (test != "loss" && test != "formats" && test != "hud_policy") Check(runtime.endSessions == 1, "STOPPING session not ended");
        bl1gotyvr::render::HudBlitter::Instance().Shutdown();
        printf("PASS: runtime %s\n", test.c_str());
        return 0;
    } catch (const std::exception& error) {
        fprintf(stderr, "FAIL: %s\n", error.what());
        xr.Shutdown();
        bl1gotyvr::render::HudBlitter::Instance().Shutdown();
        return 1;
    }
}
