#include "ScopeDeferredObserver.hpp"
#include "ScopePixelDiagnostic.hpp"

#include <Windows.h>
#include <atomic>

namespace bl1gotyvr::d3d11::scope_diagnostic {
namespace {
using Forward = void(STDMETHODCALLTYPE*)(ID3D11DeviceContext*, UINT,
    ID3D11RenderTargetView* const*, ID3D11DepthStencilView*);
std::atomic<Forward> original{nullptr};
SRWLOCK writerLock = SRWLOCK_INIT;

void STDMETHODCALLTYPE ObservedDeferredTargets(ID3D11DeviceContext* context, UINT count,
    ID3D11RenderTargetView* const* views, ID3D11DepthStencilView* depth) {
    // Original is immutable and published BEFORE the slot's atomic replacement.
    // OFF only forwards; no context state getter is used on deferred contexts.
    const Forward forward = original.load(std::memory_order_acquire);
    if (Active()) {
        for (UINT index = 0; views && index < count && index < D3D11_SIMULTANEOUS_RENDER_TARGET_COUNT; ++index) {
            if (!views[index]) continue;
            ID3D11Resource* resource = nullptr;
            views[index]->GetResource(&resource);
            ObserveResource(resource, MatchKind::RenderTarget);
            if (resource) resource->Release();
        }
    }
    forward(context, count, views, depth);
}
}

DeferredObserverResult AttachDeferredContextObserver(ID3D11DeviceContext* context) {
    if (!context || context->GetType() != D3D11_DEVICE_CONTEXT_DEFERRED)
        return DeferredObserverResult::NotDeferred;
    // Official ID3D11DeviceContext public COM slot 33, as in the existing
    // immediate-context hook. This is NOT an inferred native engine vtable.
    void** table = *reinterpret_cast<void***>(context);
    AcquireSRWLockExclusive(&writerLock);
    DeferredObserverResult result = DeferredObserverResult::UnknownOriginal;
    void* current = table[33];
    const auto observer = reinterpret_cast<void*>(&ObservedDeferredTargets);
    if (current == observer) {
        result = DeferredObserverResult::AlreadyAttached;
    } else if (current && (!original.load(std::memory_order_relaxed) ||
               current == reinterpret_cast<void*>(original.load(std::memory_order_relaxed)))) {
        DWORD protection = 0;
        if (!VirtualProtect(&table[33], sizeof(void*), PAGE_READWRITE, &protection)) {
            result = DeferredObserverResult::ProtectionFailed;
        } else {
            original.store(reinterpret_cast<Forward>(current), std::memory_order_release);
            void* replaced = InterlockedCompareExchangePointer(
                reinterpret_cast<PVOID volatile*>(&table[33]), observer, current);
            DWORD ignored = 0;
            const BOOL restored = VirtualProtect(&table[33], sizeof(void*), protection, &ignored);
            result = !restored ? DeferredObserverResult::ProtectionRestoreFailed :
                replaced == current ? DeferredObserverResult::Attached : DeferredObserverResult::ConcurrentChange;
        }
    }
    // If another deferred implementation/overlay exposes a different original,
    // leave it untouched and report incomplete coverage instead of misrouting.
    ReleaseSRWLockExclusive(&writerLock);
    return result;
}
}
