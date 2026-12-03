#pragma once

#include <d3d11.h>
#include <Windows.h>
#include <array>
#include <atomic>
#include <cstdint>

// Diagnostic only: no scope compositor, engine calls, principal camera changes,
// texture selection by dimensions, or interpretation of an arbitrary COM pointer.
namespace bl1gotyvr::d3d11::scope_diagnostic {

enum class State : uint32_t { Off, Armed, Matched, Pending, Ready, TimedOut, Failed };
enum class MatchKind : uint32_t { RenderTarget = 1, CopyDestination, ResolveDestination };

struct Status {
    uint32_t abi;
    uint32_t bytes;
    uint32_t state;
    int32_t result;
    uint64_t candidate;
    uint64_t matched;
    uint32_t format;
    uint32_t readbackCompleted;
    uint32_t pixelBytes;
    uint32_t rgbMin;
    uint32_t rgbMax;
    uint32_t matchKind;
    uint64_t matchedAt;
    uint64_t completedAt;
};
static_assert(sizeof(Status) == 72);

class Probe {
public:
    static constexpr uint32_t Abi = 1;
    static constexpr uint32_t Side = 256;
    static constexpr uint32_t PixelBytes = Side * Side * 4;

    bool Active() const noexcept;
    bool Arm(uint64_t candidate, uint32_t abi, uint64_t now);
    void ObserveResource(ID3D11Resource* resource, MatchKind kind, uint64_t now);
    void OnPresent(ID3D11DeviceContext* context, uint64_t now);
    bool ReadStatus(Status& destination);
    bool CopyPixels(uint8_t* destination, uint32_t capacity);

private:
    void Finish(State state, HRESULT result, uint64_t now);
    void ReleaseOwnedReferences();
    SRWLOCK lock_ = SRWLOCK_INIT;
    std::atomic<State> state_{State::Off};
    Status status_{Abi, sizeof(Status)};
    uint64_t deadline_ = 0;
    uint32_t matchingPresents_ = 0;
    ID3D11Texture2D* source_ = nullptr;
    ID3D11Texture2D* staging_ = nullptr;
    ID3D11Query* event_ = nullptr;
    ID3D11DeviceContext* submittedContext_ = nullptr;
    std::array<uint8_t, PixelBytes> pixels_{};
};

// Only these renderer-owned pointers may enter ObserveResource. Candidate values
// from the SDK are compared numerically and are NEVER dereferenced or AddRef'd.
bool Active() noexcept;
void ObserveResource(ID3D11Resource* resource, MatchKind kind);
void OnPresent(ID3D11DeviceContext* context);

} // namespace bl1gotyvr::d3d11::scope_diagnostic

extern "C" {
__declspec(dllexport) int32_t __cdecl BL1VRScopePixelArm(uint64_t candidate, uint32_t abi);
__declspec(dllexport) int32_t __cdecl BL1VRScopePixelStatus(
    bl1gotyvr::d3d11::scope_diagnostic::Status* status, uint32_t bytes);
__declspec(dllexport) int32_t __cdecl BL1VRScopePixelCopy(uint8_t* destination, uint32_t capacity);
}
