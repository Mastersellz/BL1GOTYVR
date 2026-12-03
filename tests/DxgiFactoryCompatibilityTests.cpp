// Real system DXGI/D3D11 WARP, without loading the proxy, game or OpenXR runtime.
#include "../src/display/DxgiFactoryCompatibility.hpp"
#include <d3d11_1.h>
#include <dxgi1_4.h>
#include <wrl/client.h>
#include <cstdio>
#include <cstring>
#include <initializer_list>
#include <stdexcept>
#include <string>

using Microsoft::WRL::ComPtr;
using bl1gotyvr::display::CreateSharedResourceCompatibleFactory;
static void Check(bool value, const char* message) {
    if (!value) throw std::runtime_error(message);
}
static unsigned calls = 0;
static void** seenOutput = nullptr;
static IID seenIid = {};
static HRESULT forwardedResult = S_FALSE;
static HRESULT WINAPI Forward(REFIID iid, void** output) {
    ++calls; seenIid = iid; seenOutput = output;
    if (output && SUCCEEDED(forwardedResult)) *output = reinterpret_cast<void*>(0x1230);
    return forwardedResult;
}
static void Forwarding() {
    void* factory = nullptr;
    Check(CreateSharedResourceCompatibleFactory(Forward, __uuidof(IDXGIFactory), &factory) == S_FALSE,
          "factory HRESULT not preserved");
    Check(calls == 1 && seenOutput == &factory && IsEqualIID(seenIid, __uuidof(IDXGIFactory)) &&
          factory == reinterpret_cast<void*>(0x1230), "factory output/IID not forwarded exactly once");
    forwardedResult = E_INVALIDARG;
    Check(CreateSharedResourceCompatibleFactory(Forward, __uuidof(IDXGIFactory1), nullptr) == E_INVALIDARG &&
          calls == 2 && seenOutput == nullptr && IsEqualIID(seenIid, __uuidof(IDXGIFactory1)),
          "failure/null output must be forwarded without a legacy retry");
    Check(CreateSharedResourceCompatibleFactory(nullptr, __uuidof(IDXGIFactory), &factory) == E_NOINTERFACE &&
          calls == 2, "missing modern entry called or silently downgraded");
}
static ComPtr<IDXGIFactory> Factory() {
    ComPtr<IDXGIFactory> factory;
    Check(SUCCEEDED(CreateSharedResourceCompatibleFactory(CreateDXGIFactory1,
        __uuidof(IDXGIFactory), reinterpret_cast<void**>(factory.GetAddressOf()))),
        "modern creation with the game's legacy IID failed");
    return factory;
}
static void Interfaces() {
    const auto factory = Factory();
    ComPtr<IDXGIFactory1> modern;
    Check(SUCCEEDED(factory.As(&modern)), "legacy caller received a DXGI 1.0-mode factory");
    ComPtr<IDXGIFactory1> direct;
    Check(SUCCEEDED(CreateSharedResourceCompatibleFactory(CreateDXGIFactory1,
        __uuidof(IDXGIFactory1), reinterpret_cast<void**>(direct.GetAddressOf()))), "modern IID failed");
}
static void Sharing() {
    const auto factory = Factory();
    ComPtr<IDXGIFactory4> factory4;
    ComPtr<IDXGIAdapter> warp;
    Check(SUCCEEDED(factory.As(&factory4)) && SUCCEEDED(factory4->EnumWarpAdapter(IID_PPV_ARGS(&warp))),
          "system WARP adapter unavailable");
    ComPtr<ID3D11Device> producer, consumer;
    ComPtr<ID3D11DeviceContext> producerContext, consumerContext;
    Check(SUCCEEDED(D3D11CreateDevice(warp.Get(), D3D_DRIVER_TYPE_UNKNOWN, nullptr, 0,
        nullptr, 0, D3D11_SDK_VERSION, &producer, nullptr, &producerContext)), "producer WARP device");
    Check(SUCCEEDED(D3D11CreateDevice(warp.Get(), D3D_DRIVER_TYPE_UNKNOWN, nullptr, 0,
        nullptr, 0, D3D11_SDK_VERSION, &consumer, nullptr, &consumerContext)), "consumer WARP device");
    for (bool ntHandle : {false, true}) {
        D3D11_TEXTURE2D_DESC desc = {};
        desc.Width = desc.Height = 32;
        desc.MipLevels = desc.ArraySize = desc.SampleDesc.Count = 1;
        desc.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
        desc.BindFlags = D3D11_BIND_RENDER_TARGET | D3D11_BIND_SHADER_RESOURCE;
        desc.MiscFlags = D3D11_RESOURCE_MISC_SHARED_KEYEDMUTEX |
            (ntHandle ? D3D11_RESOURCE_MISC_SHARED_NTHANDLE : 0);
        ComPtr<ID3D11Texture2D> texture, opened;
        Check(SUCCEEDED(producer->CreateTexture2D(&desc, nullptr, &texture)),
              "DXGI factory rejected a keyed-mutex shared texture");
        HANDLE shared = nullptr;
        if (ntHandle) {
            ComPtr<IDXGIResource1> resource;
            ComPtr<ID3D11Device1> consumer1;
            Check(SUCCEEDED(texture.As(&resource)) && SUCCEEDED(consumer.As(&consumer1)), "NT shared interfaces");
            Check(SUCCEEDED(resource->CreateSharedHandle(nullptr,
                DXGI_SHARED_RESOURCE_READ | DXGI_SHARED_RESOURCE_WRITE, nullptr, &shared)), "NT shared handle");
            const HRESULT result = consumer1->OpenSharedResource1(shared, IID_PPV_ARGS(&opened));
            CloseHandle(shared);
            Check(SUCCEEDED(result), "OpenSharedResource1");
        } else {
            ComPtr<IDXGIResource> resource;
            Check(SUCCEEDED(texture.As(&resource)) && SUCCEEDED(resource->GetSharedHandle(&shared)), "legacy shared handle");
            Check(SUCCEEDED(consumer->OpenSharedResource(shared, IID_PPV_ARGS(&opened))), "OpenSharedResource");
        }
        ComPtr<IDXGIKeyedMutex> producerMutex, consumerMutex;
        Check(SUCCEEDED(texture.As(&producerMutex)) && SUCCEEDED(opened.As(&consumerMutex)), "shared mutex interfaces");
        // WAIT_TIMEOUT/WAIT_ABANDONED are positive HRESULTs: require S_OK.
        Check(producerMutex->AcquireSync(0, 5000) == S_OK, "producer mutex acquire");
        ComPtr<ID3D11RenderTargetView> rtv;
        Check(SUCCEEDED(producer->CreateRenderTargetView(texture.Get(), nullptr, &rtv)), "producer RTV");
        const float color[4] = {.2f, .4f, .6f, 1.0f};
        producerContext->ClearRenderTargetView(rtv.Get(), color);
        producerContext->Flush();
        Check(producerMutex->ReleaseSync(1) == S_OK, "producer mutex release");
        Check(consumerMutex->AcquireSync(1, 5000) == S_OK, "consumer mutex acquire");
        desc.Usage = D3D11_USAGE_STAGING;
        desc.BindFlags = desc.MiscFlags = 0;
        desc.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
        ComPtr<ID3D11Texture2D> staging;
        Check(SUCCEEDED(consumer->CreateTexture2D(&desc, nullptr, &staging)), "consumer staging");
        consumerContext->CopyResource(staging.Get(), opened.Get());
        D3D11_MAPPED_SUBRESOURCE mapped = {};
        Check(SUCCEEDED(consumerContext->Map(staging.Get(), 0, D3D11_MAP_READ, 0, &mapped)), "shared pixel readback");
        const auto* rgba = static_cast<const unsigned char*>(mapped.pData);
        const bool correct = rgba[0] == 51 && rgba[1] == 102 && rgba[2] == 153 && rgba[3] == 255;
        consumerContext->Unmap(staging.Get(), 0);
        Check(consumerMutex->ReleaseSync(0) == S_OK, "consumer mutex release");
        Check(correct, "consumer did not observe the producer's shared pixels");
    }
}
int main(int argc, char** argv) {
    try {
        const std::string test = argc > 1 ? argv[1] : "forwarding";
        if (test == "forwarding") Forwarding();
        else if (test == "interfaces") Interfaces();
        else if (test == "sharing") Sharing();
        else throw std::runtime_error("unknown case");
        printf("PASS: DXGI factory %s\n", test.c_str());
        return 0;
    } catch (const std::exception& error) {
        fprintf(stderr, "FAIL: %s\n", error.what());
        return 1;
    }
}
