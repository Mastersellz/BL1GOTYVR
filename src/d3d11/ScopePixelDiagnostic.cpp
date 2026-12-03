#include "ScopePixelDiagnostic.hpp"

#include <algorithm>
#include <cstring>

namespace bl1gotyvr::d3d11::scope_diagnostic {
namespace {
Probe probe;
bool IsRgba(DXGI_FORMAT format) {
    return format == DXGI_FORMAT_R8G8B8A8_UNORM || format == DXGI_FORMAT_R8G8B8A8_UNORM_SRGB ||
        format == DXGI_FORMAT_R8G8B8A8_TYPELESS;
}
bool IsBgra(DXGI_FORMAT format) {
    return format == DXGI_FORMAT_B8G8R8A8_UNORM || format == DXGI_FORMAT_B8G8R8A8_UNORM_SRGB ||
        format == DXGI_FORMAT_B8G8R8A8_TYPELESS;
}
}

bool Probe::Active() const noexcept {
    const State state = state_.load(std::memory_order_acquire);
    return state == State::Armed || state == State::Matched || state == State::Pending;
}

bool Probe::Arm(uint64_t candidate, uint32_t abi, uint64_t now) {
    if (abi != Abi || candidate < 0x10000 || candidate >= 0x800000000000ull || candidate % 8) return false;
    AcquireSRWLockExclusive(&lock_);
    const bool accepted = state_.load(std::memory_order_relaxed) == State::Off;
    if (accepted) {
        status_.candidate = candidate;
        status_.state = static_cast<uint32_t>(State::Armed);
        deadline_ = now + 5000;
        state_.store(State::Armed, std::memory_order_release);
    }
    ReleaseSRWLockExclusive(&lock_);
    return accepted;
}

void Probe::ReleaseOwnedReferences() {
    // Only our normal D3D11 COM references. No native UE3/RHI resource is freed,
    // no forced Flush/GC/fence wait, and no engine object is destroyed.
    if (submittedContext_) { submittedContext_->Release(); submittedContext_ = nullptr; }
    if (event_) { event_->Release(); event_ = nullptr; }
    if (staging_) { staging_->Release(); staging_ = nullptr; }
    if (source_) { source_->Release(); source_ = nullptr; }
}

void Probe::Finish(State state, HRESULT result, uint64_t now) {
    ReleaseOwnedReferences();
    status_.state = static_cast<uint32_t>(state);
    status_.result = static_cast<int32_t>(result);
    status_.completedAt = now;
    state_.store(state, std::memory_order_release);
}

void Probe::ObserveResource(ID3D11Resource* resource, MatchKind kind, uint64_t now) {
    if (!resource || state_.load(std::memory_order_acquire) != State::Armed) return;
    AcquireSRWLockExclusive(&lock_);
    if (state_.load(std::memory_order_relaxed) != State::Armed) {
        ReleaseSRWLockExclusive(&lock_);
        return;
    }
    if (now >= deadline_) {
        Finish(State::TimedOut, HRESULT_FROM_WIN32(WAIT_TIMEOUT), now);
        ReleaseSRWLockExclusive(&lock_);
        return;
    }
    ID3D11Texture2D* texture = nullptr;
    const HRESULT result = resource->QueryInterface(__uuidof(ID3D11Texture2D), reinterpret_cast<void**>(&texture));
    if (SUCCEEDED(result) && texture) {
        if (reinterpret_cast<uintptr_t>(texture) == status_.candidate) {
            D3D11_TEXTURE2D_DESC desc = {};
            texture->GetDesc(&desc);
            if (desc.Width != Side || desc.Height != Side || desc.ArraySize != 1 || desc.MipLevels != 1 ||
                desc.SampleDesc.Count != 1 || (!IsRgba(desc.Format) && !IsBgra(desc.Format)) ||
                !(desc.BindFlags & D3D11_BIND_RENDER_TARGET) || desc.Usage != D3D11_USAGE_DEFAULT) {
                Finish(State::Failed, E_INVALIDARG, now);
            } else {
                source_ = texture; // Own the actual QueryInterface reference, not the supplied number.
                texture = nullptr;
                status_.matched = status_.candidate;
                status_.format = static_cast<uint32_t>(desc.Format);
                status_.matchKind = static_cast<uint32_t>(kind);
                status_.matchedAt = now;
                status_.state = static_cast<uint32_t>(State::Matched);
                deadline_ = now + 5000;
                state_.store(State::Matched, std::memory_order_release);
            }
        }
        if (texture) texture->Release();
    }
    ReleaseSRWLockExclusive(&lock_);
}

void Probe::OnPresent(ID3D11DeviceContext* context, uint64_t now) {
    if (!Active()) return;
    AcquireSRWLockExclusive(&lock_);
    State state = state_.load(std::memory_order_relaxed);
    if (state != State::Armed && state != State::Matched && state != State::Pending) {
        ReleaseSRWLockExclusive(&lock_);
        return;
    }
    if (now >= deadline_) {
        Finish(State::TimedOut, HRESULT_FROM_WIN32(WAIT_TIMEOUT), now);
    } else if (context && context->GetType() == D3D11_DEVICE_CONTEXT_IMMEDIATE) {
        if (state == State::Matched) {
            // Let a subsequently submitted capture pass reach the main Present.
            // This delay is NOT proof of any scene draw or matching XR view pair.
            {
                ID3D11Device* sourceDevice = nullptr;
                ID3D11Device* contextDevice = nullptr;
                source_->GetDevice(&sourceDevice);
                context->GetDevice(&contextDevice);
                if (sourceDevice && sourceDevice == contextDevice && ++matchingPresents_ >= 2) {
                    D3D11_TEXTURE2D_DESC desc = {};
                    source_->GetDesc(&desc);
                    desc.Usage = D3D11_USAGE_STAGING;
                    desc.BindFlags = 0;
                    desc.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
                    desc.MiscFlags = 0;
                    HRESULT result = contextDevice->CreateTexture2D(&desc, nullptr, &staging_);
                    if (SUCCEEDED(result)) {
                        D3D11_QUERY_DESC query = {D3D11_QUERY_EVENT, 0};
                        result = contextDevice->CreateQuery(&query, &event_);
                    }
                    if (FAILED(result)) {
                        Finish(State::Failed, result, now);
                    } else {
                        context->CopyResource(staging_, source_);
                        context->End(event_);
                        submittedContext_ = context;
                        context->AddRef();
                        status_.state = static_cast<uint32_t>(State::Pending);
                        state_.store(State::Pending, std::memory_order_release);
                    }
                }
                if (contextDevice) contextDevice->Release();
                if (sourceDevice) sourceDevice->Release();
            }
        } else if (state == State::Pending && context == submittedContext_) {
            BOOL complete = FALSE;
            const HRESULT result = context->GetData(event_, &complete, sizeof(complete), D3D11_ASYNC_GETDATA_DONOTFLUSH);
            if (FAILED(result)) {
                Finish(State::Failed, result, now);
            } else if (result == S_OK && complete) {
                D3D11_MAPPED_SUBRESOURCE mapped = {};
                const HRESULT mappedResult = context->Map(staging_, 0, D3D11_MAP_READ, D3D11_MAP_FLAG_DO_NOT_WAIT, &mapped);
                if (SUCCEEDED(mappedResult)) {
                    if (!mapped.pData || mapped.RowPitch < Side * 4) {
                        context->Unmap(staging_, 0);
                        Finish(State::Failed, E_UNEXPECTED, now);
                    } else {
                        uint32_t low = 255, high = 0;
                        const bool bgra = IsBgra(static_cast<DXGI_FORMAT>(status_.format));
                        for (uint32_t y = 0; y < Side; ++y) {
                            const auto* row = static_cast<const uint8_t*>(mapped.pData) + y * mapped.RowPitch;
                            for (uint32_t x = 0; x < Side; ++x) {
                                auto* pixel = pixels_.data() + (y * Side + x) * 4;
                                pixel[0] = row[x * 4 + (bgra ? 2 : 0)];
                                pixel[1] = row[x * 4 + 1];
                                pixel[2] = row[x * 4 + (bgra ? 0 : 2)];
                                pixel[3] = row[x * 4 + 3];
                                for (uint32_t channel = 0; channel < 3; ++channel) {
                                    low = std::min(low, static_cast<uint32_t>(pixel[channel]));
                                    high = std::max(high, static_cast<uint32_t>(pixel[channel]));
                                }
                            }
                        }
                        context->Unmap(staging_, 0);
                        status_.readbackCompleted = 1;
                        status_.pixelBytes = PixelBytes;
                        status_.rgbMin = low;
                        status_.rgbMax = high;
                        Finish(State::Ready, S_OK, now);
                    }
                } else if (mappedResult != DXGI_ERROR_WAS_STILL_DRAWING) {
                    Finish(State::Failed, mappedResult, now);
                }
            }
        }
    }
    ReleaseSRWLockExclusive(&lock_);
}

bool Probe::ReadStatus(Status& destination) {
    AcquireSRWLockShared(&lock_);
    destination = status_;
    ReleaseSRWLockShared(&lock_);
    return true;
}

bool Probe::CopyPixels(uint8_t* destination, uint32_t capacity) {
    if (!destination || capacity < PixelBytes) return false;
    AcquireSRWLockShared(&lock_);
    const bool ready = state_.load(std::memory_order_relaxed) == State::Ready;
    if (ready) std::memcpy(destination, pixels_.data(), PixelBytes);
    ReleaseSRWLockShared(&lock_);
    return ready;
}

bool Active() noexcept { return probe.Active(); }
void ObserveResource(ID3D11Resource* resource, MatchKind kind) {
    probe.ObserveResource(resource, kind, GetTickCount64());
}
void OnPresent(ID3D11DeviceContext* context) { probe.OnPresent(context, GetTickCount64()); }
} // namespace bl1gotyvr::d3d11::scope_diagnostic

extern "C" int32_t __cdecl BL1VRScopePixelArm(uint64_t candidate, uint32_t abi) {
    return bl1gotyvr::d3d11::scope_diagnostic::probe.Arm(candidate, abi, GetTickCount64()) ? 1 : 0;
}
extern "C" int32_t __cdecl BL1VRScopePixelStatus(
    bl1gotyvr::d3d11::scope_diagnostic::Status* status, uint32_t bytes) {
    if (!status || bytes != sizeof(*status)) return 0;
    return bl1gotyvr::d3d11::scope_diagnostic::probe.ReadStatus(*status) ? 1 : 0;
}
extern "C" int32_t __cdecl BL1VRScopePixelCopy(uint8_t* destination, uint32_t capacity) {
    return bl1gotyvr::d3d11::scope_diagnostic::probe.CopyPixels(destination, capacity) ? 1 : 0;
}
