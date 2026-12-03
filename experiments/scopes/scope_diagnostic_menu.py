"""Existing Mods-menu access; no new hotkey, console dependency or auto-trial."""

import importlib


def register_menu(bridge, api=None):
    if api is None:
        api = importlib.import_module("mods_base")

    def request(action):
        # UI callbacks only queue work; engine calls still wait for PlayerTick.
        bridge.dispatch("bl1_scope_capture " + action, len("bl1_scope_capture"))

    options = (
        api.ButtonOption("Preflight", display_name="1. Comprobar (sin crear objetos)",
                         description="Comprueba firmas/plantillas. Cierra el menu para permitir PlayerTick.",
                         on_press=lambda _: request("preflight")),
        api.ButtonOption("SingleTrial", display_name="2. Probar captura una vez (30 s)",
                         description="Prueba experimental 256x256 / 10 fps solicitados. NO muestra una mira en VR.",
                         on_press=lambda _: request("run")),
        api.ButtonOption("Stop", display_name="3. Detener prueba",
                         description="Solicita desconexion en el proximo PlayerTick valido; no fuerza GC ni libera GPU.",
                         on_press=lambda _: request("stop")),
        api.ButtonOption("Status", display_name="4. Estado (ver unrealsdk.log)",
                         description="Solo escribe estado cacheado; no lee memoria ni crea objetos.",
                          on_press=lambda _: request("status")),
        api.ButtonOption("PixelTrial", display_name="5. Probar y guardar imagen GPU (30 s)",
                         description="Solo con la DLL diagnostica compatible. Prueba explicita y unica; guarda PNG si hay coincidencia real. NO son miras VR.",
                         on_press=lambda _: request("pixels")),
    )
    mod = api.build_mod(
        name="VR Scope Capture - Diagnostico (NO miras)",
        description="Diagnostico experimental separado. No son las miras fisicas. "
                    "Comprobar no crea objetos; Probar permite una unica captura temporal. "
                     "El ensayo GPU requiere una DLL diagnostica compatible y sigue sin publicar imagenes VR. "
                     "HUD, DXGI, controles y perfiles no se modifican por estos botones.",
        options=options, keybinds=(), hooks=(), commands=(), auto_enable=False,
        deregister_same_settings=False,
        on_enable=lambda: bridge.sdk.logging.info("[ScopeComponentDiagnostic] Menu enabled; capture remains OFF until explicit Probar."),
        on_disable=bridge.probe.request_stop,
    )
    bridge.sdk.logging.info("[ScopeComponentDiagnostic] Mods-menu buttons registered; no console/hotkey required. Capture OFF.")
    return mod
