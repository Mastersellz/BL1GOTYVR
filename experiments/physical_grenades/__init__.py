"""Physical hand grenade throws; local authority only, no vanilla animation."""
from mods_base import build_mod
from .sdk_grenades import bootstrap
from .sdk_pause_menu import bootstrap as bootstrap_pause_menu

__version__ = "0.4.3"
backend = bootstrap()
pause_backend = bootstrap_pause_menu()  # Read-only UI observer; not gated by grenade mode/ammo.
mod = build_mod(
    name="VR - Granadas físicas (lanzamiento con LT)",
    description="Mano izquierda a cadera derecha; LT para agarrar; soltar retira el modelo. "
                 "Mueve la mano y suelta LT para lanzar desde la mano. "
                 "Soltar quieto o devolver a la cadera cancela sin gastar. Solo anfitrión/local.",
    auto_enable=True, hooks=(), keybinds=(), commands=(),
    deregister_same_settings=False,
    on_enable=lambda: backend.set_enabled(True) if backend is not None else None,
    on_disable=lambda: backend.set_enabled(False) if backend is not None else None,
)
