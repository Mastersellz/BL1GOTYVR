#pragma once
#include <d3d11.h>

namespace bl1gotyvr::d3d11::scope_diagnostic {
enum class DeferredObserverResult {
    Attached, AlreadyAttached, NotDeferred, UnknownOriginal, ProtectionFailed, ConcurrentChange, ProtectionRestoreFailed
};

// Observe only the public D3D11 deferred-context OMSetRenderTargets interface.
// Never changes the submitted arguments or calls any private UE3/RHI vtable.
DeferredObserverResult AttachDeferredContextObserver(ID3D11DeviceContext* context);
}
