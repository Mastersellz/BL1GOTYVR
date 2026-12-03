#pragma once
#include <d3d11.h>

namespace bl1gotyvr { namespace render {

// A fullscreen triangle only supplies VS/PS data. Inheriting the engine's GS
// can discard it entirely; active tessellation stages are invalid for it too.
// Preserve class instances as well as shaders when restoring the game state.
class FullscreenStages {
public:
    explicit FullscreenStages(ID3D11DeviceContext* context) : m_context(context) {
        context->GSGetShader(&m_gs, m_gsInstances, &m_gsCount);
        context->HSGetShader(&m_hs, m_hsInstances, &m_hsCount);
        context->DSGetShader(&m_ds, m_dsInstances, &m_dsCount);
        context->GSSetShader(nullptr, nullptr, 0);
        context->HSSetShader(nullptr, nullptr, 0);
        context->DSSetShader(nullptr, nullptr, 0);
    }
    ~FullscreenStages() {
        m_context->GSSetShader(m_gs, m_gsInstances, m_gsCount);
        m_context->HSSetShader(m_hs, m_hsInstances, m_hsCount);
        m_context->DSSetShader(m_ds, m_dsInstances, m_dsCount);
        if (m_gs) m_gs->Release();
        if (m_hs) m_hs->Release();
        if (m_ds) m_ds->Release();
        for (UINT i = 0; i < m_gsCount; ++i) m_gsInstances[i]->Release();
        for (UINT i = 0; i < m_hsCount; ++i) m_hsInstances[i]->Release();
        for (UINT i = 0; i < m_dsCount; ++i) m_dsInstances[i]->Release();
    }
    FullscreenStages(const FullscreenStages&) = delete;
    FullscreenStages& operator=(const FullscreenStages&) = delete;

private:
    ID3D11DeviceContext* m_context;
    ID3D11GeometryShader* m_gs = nullptr;
    ID3D11HullShader* m_hs = nullptr;
    ID3D11DomainShader* m_ds = nullptr;
    ID3D11ClassInstance* m_gsInstances[256] = {};
    ID3D11ClassInstance* m_hsInstances[256] = {};
    ID3D11ClassInstance* m_dsInstances[256] = {};
    UINT m_gsCount = 256, m_hsCount = 256, m_dsCount = 256;
};

}} // namespace bl1gotyvr::render
