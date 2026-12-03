#include "../src/d3d11/ScopePixelDiagnostic.hpp"
#include "../src/d3d11/ScopeDeferredObserver.hpp"
#include <wrl/client.h>
#include <cstring>
#include <cstdio>
#include <stdexcept>
#include <string>
#include <vector>

using Microsoft::WRL::ComPtr;
using namespace bl1gotyvr::d3d11::scope_diagnostic;

// Standalone public-interface forwarding sentinel. It still calls the actual
// WARP method with the original arguments; never installed in the game.
using TargetsForward = void(STDMETHODCALLTYPE*)(ID3D11DeviceContext*, UINT,
    ID3D11RenderTargetView* const*, ID3D11DepthStencilView*);
static TargetsForward testTargetsOriginal = nullptr;
static UINT testTargetCalls = 0;
static ID3D11DeviceContext* testTargetContext = nullptr;
static ID3D11RenderTargetView* testTargetView = nullptr;
static void STDMETHODCALLTYPE TestTargetsSentinel(ID3D11DeviceContext* context, UINT count,
    ID3D11RenderTargetView* const* views, ID3D11DepthStencilView* depth) {
    ++testTargetCalls;
    testTargetContext = context;
    testTargetView = count && views ? views[0] : nullptr;
    testTargetsOriginal(context, count, views, depth);
}

static void Check(bool value, const char* message) {
    if (!value) throw std::runtime_error(message);
}
static Status Current(Probe& probe) {
    Status result{};
    Check(probe.ReadStatus(result), "status read failed");
    return result;
}
static ComPtr<ID3D11Texture2D> Texture(ID3D11Device* device, DXGI_FORMAT format,
                                     const void* pixels, UINT side = Probe::Side) {
    D3D11_TEXTURE2D_DESC desc{};
    desc.Width = desc.Height = side;
    desc.ArraySize = desc.MipLevels = desc.SampleDesc.Count = 1;
    desc.Format = format;
    desc.BindFlags = D3D11_BIND_RENDER_TARGET | D3D11_BIND_SHADER_RESOURCE;
    D3D11_SUBRESOURCE_DATA initial{pixels, side * 4, 0};
    ComPtr<ID3D11Texture2D> result;
    Check(SUCCEEDED(device->CreateTexture2D(&desc, pixels ? &initial : nullptr, &result)), "create texture failed");
    return result;
}

static void Complete(Probe& probe, ID3D11DeviceContext* context, uint64_t now) {
    probe.OnPresent(context, now);
    Check(Current(probe).state == static_cast<uint32_t>(State::Matched), "copy was not delayed until second Present");
    probe.OnPresent(context, now + 1);
    Check(Current(probe).state == static_cast<uint32_t>(State::Pending), "copy was not submitted");
    // Explicit flushing/waiting belongs ONLY to this isolated WARP test.
    // The production probe always uses DONOTFLUSH and non-blocking Map.
    context->Flush();
    const auto deadline = GetTickCount64() + 5000;
    while (Current(probe).state == static_cast<uint32_t>(State::Pending) && GetTickCount64() < deadline) {
        probe.OnPresent(context, now + 2);
        Sleep(1);
    }
    Check(Current(probe).state == static_cast<uint32_t>(State::Ready), "WARP readback did not finish");
}

int main(int argc, char** argv) {
    try {
        const std::string which = argc == 2 ? argv[1] : "";
        Probe probe;
        if (which == "off") {
            Check(!probe.Active(), "default not OFF");
            probe.ObserveResource(reinterpret_cast<ID3D11Resource*>(0x10000), MatchKind::RenderTarget, 1);
            probe.OnPresent(reinterpret_cast<ID3D11DeviceContext*>(0x10000), 1);
            Check(Current(probe).state == static_cast<uint32_t>(State::Off), "OFF touched the fake pointers");
            Check(!probe.Arm(0, Probe::Abi, 0), "accepted zero candidate");
            Check(!probe.Arm(0x10001, Probe::Abi, 0), "accepted unaligned candidate");
            Check(!probe.Arm(0x10000, Probe::Abi + 1, 0), "accepted wrong ABI");
            Check(!probe.CopyPixels(nullptr, 0), "copied unavailable pixels");
            return 0;
        }
        if (which == "timeout") {
            Check(probe.Arm(0x10000, Probe::Abi, 0), "arm failed");
            Check(!probe.Arm(0x20000, Probe::Abi, 1), "rearmed live trial");
            probe.OnPresent(nullptr, 5000);
            Check(Current(probe).state == static_cast<uint32_t>(State::TimedOut), "timeout missing");
            Check(!probe.Arm(0x20000, Probe::Abi, 5001), "single-use budget reset");
            return 0;
        }
        ComPtr<ID3D11Device> device;
        ComPtr<ID3D11DeviceContext> context;
        D3D_FEATURE_LEVEL level;
        Check(SUCCEEDED(D3D11CreateDevice(nullptr, D3D_DRIVER_TYPE_WARP, nullptr, 0, nullptr, 0,
            D3D11_SDK_VERSION, &device, &level, &context)), "WARP device creation failed");
        std::vector<uint8_t> input(Probe::PixelBytes);
        for (uint32_t y = 0; y < Probe::Side; ++y) for (uint32_t x = 0; x < Probe::Side; ++x) {
            const auto index = (y * Probe::Side + x) * 4;
            input[index] = static_cast<uint8_t>(x);
            input[index + 1] = static_cast<uint8_t>(y);
            input[index + 2] = static_cast<uint8_t>((x + y) % 256);
            input[index + 3] = 255;
        }
        const bool bgra = which == "bgra" || which == "bgra_typeless" || which == "bgra_srgb";
        const bool typeless = which == "rgba_typeless" || which == "bgra_typeless";
        const bool srgb = which == "rgba_srgb" || which == "bgra_srgb";
        const auto format = bgra ? (typeless ? DXGI_FORMAT_B8G8R8A8_TYPELESS : srgb ? DXGI_FORMAT_B8G8R8A8_UNORM_SRGB : DXGI_FORMAT_B8G8R8A8_UNORM) :
            (typeless ? DXGI_FORMAT_R8G8B8A8_TYPELESS : srgb ? DXGI_FORMAT_R8G8B8A8_UNORM_SRGB : DXGI_FORMAT_R8G8B8A8_UNORM);
        auto texture = Texture(device.Get(), format,
                               input.data(), which == "wrong_extent" ? 128 : Probe::Side);
        const uint64_t candidate = reinterpret_cast<uintptr_t>(texture.Get());
        if (which == "deferred_observer") {
            ComPtr<ID3D11DeviceContext> deferred;
            Check(SUCCEEDED(device->CreateDeferredContext(0, &deferred)), "observer deferred context failed");
            Check(AttachDeferredContextObserver(context.Get()) == DeferredObserverResult::NotDeferred,
                  "observer modified an immediate context");
            void** table = *reinterpret_cast<void***>(deferred.Get());
            testTargetsOriginal = reinterpret_cast<TargetsForward>(table[33]);
            DWORD protection = 0;
            Check(VirtualProtect(&table[33], sizeof(void*), PAGE_READWRITE, &protection) != FALSE, "test sentinel protection failed");
            table[33] = reinterpret_cast<void*>(&TestTargetsSentinel);
            DWORD ignored = 0;
            Check(VirtualProtect(&table[33], sizeof(void*), protection, &ignored) != FALSE, "test sentinel restore failed");
            Check(AttachDeferredContextObserver(deferred.Get()) == DeferredObserverResult::Attached, "observer attach failed");
            Check(AttachDeferredContextObserver(deferred.Get()) == DeferredObserverResult::AlreadyAttached, "observer attach was not idempotent");
            ComPtr<ID3D11RenderTargetView> view;
            Check(SUCCEEDED(device->CreateRenderTargetView(texture.Get(), nullptr, &view)), "observer RTV failed");
            ID3D11RenderTargetView* views[] = {view.Get()};
            deferred->OMSetRenderTargets(1, views, nullptr);
            ComPtr<ID3D11CommandList> commands;
            Check(SUCCEEDED(deferred->FinishCommandList(FALSE, &commands)), "OFF command recording failed");
            context->ExecuteCommandList(commands.Get(), FALSE);
            Check(testTargetCalls == 1 && testTargetContext == deferred.Get() && testTargetView == view.Get(),
                  "OFF observer did not forward original RTV bind");
            Status native{};
            Check(BL1VRScopePixelStatus(&native, sizeof(native)) == 1 && native.state == 0, "observer armed itself");
            Check(BL1VRScopePixelArm(candidate, Probe::Abi) == 1, "explicit native observer arm failed");
            deferred->OMSetRenderTargets(1, views, nullptr);
            Check(testTargetCalls == 2 && testTargetContext == deferred.Get() && testTargetView == view.Get(),
                  "ON observer did not forward original RTV bind");
            const float red[] = {1, 0, 0, 1};
            deferred->ClearRenderTargetView(view.Get(), red);
            commands.Reset();
            Check(SUCCEEDED(deferred->FinishCommandList(FALSE, &commands)), "ON command recording failed");
            context->ExecuteCommandList(commands.Get(), FALSE);
            Check(BL1VRScopePixelStatus(&native, sizeof(native)) == 1 && native.state == 2, "deferred RTV identity not matched");
            bl1gotyvr::d3d11::scope_diagnostic::OnPresent(context.Get());
            bl1gotyvr::d3d11::scope_diagnostic::OnPresent(context.Get());
            context->Flush(); // Standalone WARP test only.
            const auto deadline = GetTickCount64() + 5000;
            do {
                bl1gotyvr::d3d11::scope_diagnostic::OnPresent(context.Get());
                BL1VRScopePixelStatus(&native, sizeof(native));
                if (native.state != 3) break;
                Sleep(1);
            } while (GetTickCount64() < deadline);
            Check(native.state == 4 && native.readbackCompleted == 1, "deferred observer readback failed");
            std::vector<uint8_t> rgba(Probe::PixelBytes);
            Check(BL1VRScopePixelCopy(rgba.data(), Probe::PixelBytes) == 1, "deferred observer pixels unavailable");
            for (size_t i = 0; i < rgba.size(); i += 4)
                Check(rgba[i] == 255 && rgba[i + 1] == 0 && rgba[i + 2] == 0 && rgba[i + 3] == 255,
                      "deferred commands were not executed/forwarded faithfully");
            return 0;
        }
        Check(probe.Arm(which == "identity" ? 0x10000 : candidate, Probe::Abi, 0), "arm failed");
        probe.ObserveResource(texture.Get(), MatchKind::RenderTarget, 10);
        if (which == "identity") {
            Check(Current(probe).state == static_cast<uint32_t>(State::Armed), "selected a same-size texture without pointer identity");
            probe.OnPresent(nullptr, 5000);
            Check(Current(probe).state == static_cast<uint32_t>(State::TimedOut), "identity timeout failed");
        } else if (which == "wrong_extent") {
            Check(Current(probe).state == static_cast<uint32_t>(State::Failed), "wrong dimensions accepted");
            Check(!probe.Active(), "failed trial remained active");
        } else if (which == "deferred") {
            ComPtr<ID3D11DeviceContext> deferred;
            Check(SUCCEEDED(device->CreateDeferredContext(0, &deferred)), "deferred context failed");
            probe.OnPresent(deferred.Get(), 20);
            probe.OnPresent(deferred.Get(), 21);
            Check(Current(probe).state == static_cast<uint32_t>(State::Matched), "submitted readback on deferred context");
            probe.OnPresent(nullptr, 5010);
            Check(Current(probe).state == static_cast<uint32_t>(State::TimedOut), "matched source timeout failed");
        } else if (which == "device") {
            ComPtr<ID3D11Device> other;
            ComPtr<ID3D11DeviceContext> otherContext;
            Check(SUCCEEDED(D3D11CreateDevice(nullptr, D3D_DRIVER_TYPE_WARP, nullptr, 0, nullptr, 0,
                D3D11_SDK_VERSION, &other, &level, &otherContext)), "second WARP device failed");
            probe.OnPresent(otherContext.Get(), 20);
            probe.OnPresent(otherContext.Get(), 21);
            Check(Current(probe).state == static_cast<uint32_t>(State::Matched), "cross-device copy attempted");
            Complete(probe, context.Get(), 30);
        } else if (which == "rgba" || bgra || typeless || srgb) {
            Complete(probe, context.Get(), 20);
            std::vector<uint8_t> output(Probe::PixelBytes);
            Check(!probe.CopyPixels(output.data(), Probe::PixelBytes - 1), "undersized destination accepted");
            Check(probe.CopyPixels(output.data(), Probe::PixelBytes), "pixel copy failed");
            if (bgra) for (size_t index = 0; index < input.size(); index += 4) std::swap(input[index], input[index + 2]);
            Check(input == output, "readback/channel ordering differs");
            const auto status = Current(probe);
            Check(status.readbackCompleted == 1 && status.pixelBytes == Probe::PixelBytes, "readback metadata missing");
            Check(status.rgbMin == 0 && status.rgbMax == 255, "range metadata differs");
            Check(!probe.Active() && !probe.Arm(candidate, Probe::Abi, 50), "completed trial rearmed");
        } else {
            throw std::runtime_error("unknown test case");
        }
        return 0;
    } catch (const std::exception& error) {
        std::fprintf(stderr, "Scope pixel diagnostic: %s\n", error.what());
        return 1;
    }
}
