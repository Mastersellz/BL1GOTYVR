#pragma once
#include <Windows.h>

namespace bl1gotyvr::display {

using CreateDxgiFactoryFn = HRESULT(WINAPI*)(REFIID, void**);

// Preserve the caller's requested interface, but create the factory in DXGI
// 1.1 mode. A legacy factory may expose newer interfaces while still rejecting
// the keyed-mutex shared textures required by SteamVR's D3D11 synchronization.
// Do not silently fall back to DXGI 1.0 after an error.
inline HRESULT CreateSharedResourceCompatibleFactory(CreateDxgiFactoryFn createFactory1,
                                                      REFIID riid, void** factory) {
    if (!createFactory1) return E_NOINTERFACE;
    return createFactory1(riid, factory);
}

} // namespace bl1gotyvr::display
