"""Read-only pause movie observer, independent of grenade/reload availability."""
import importlib
import threading

if __package__:
    from .sdk_grenades import address, fn_schema, prop_schema, BOOL
else:
    from sdk_grenades import address, fn_schema, prop_schema, BOOL

TICK = "WillowGame.WillowPlayerController:PlayerTick"
MENU = "WillowGame.WillowGFxMenuPause"


class PauseMenuBackend:
    def __init__(self, sdk, weak, native):
        self.sdk, self.weak, self.native = sdk, weak, native
        self.id = "BL1VRPauseMovie_v1"
        self.registered = []
        self.pc = self.menu = None
        self.last_state = None
        self.last_error = None
        self.in_sample = False
        self.game_thread = None

    def is_a(self, obj, path):
        return obj is not None and obj.Class._inherits(self.sdk.find_class(path))

    def local(self, pc):
        return (self.is_a(pc, "WillowGame.WillowPlayerController") and
                not str(pc.Name).startswith("Default__") and
                self.is_a(pc.Player, "Engine.LocalPlayer") and pc.Pawn is not None and
                address(pc.Pawn.Controller) == address(pc))

    def install(self):
        cls = self.sdk.find_class(MENU)
        fn_schema(self.sdk.find_class("WillowGame.WillowPlayerController"),
                  "IsPauseMenuPlaying", {}, {"ReturnValue": BOOL})
        prop_schema(cls, "wpOwner", "ObjectProperty", 8)
        fn_schema(cls, "Start", {"StartPaused": BOOL}, {"ReturnValue": BOOL})
        for name in ("OnTick", "OnClose"):
            fn_schema(cls, name, {})
        hooks = ((TICK, self.player_tick),) + tuple((MENU + ":" + name, self.menu_event)
                                                  for name in ("Start", "OnTick", "OnClose"))
        try:
            for path, callback in hooks:
                if self.sdk.hooks.has_hook(path, self.sdk.hooks.Type.POST, self.id):
                    raise RuntimeError("Pause movie observer already installed")
                if not self.sdk.hooks.add_hook(path, self.sdk.hooks.Type.POST, self.id, callback):
                    raise RuntimeError("Could not register pause movie observer")
                self.registered.append(path)
        except Exception:
            for path in self.registered:
                self.sdk.hooks.remove_hook(path, self.sdk.hooks.Type.POST, self.id)
            self.registered.clear()
            self.native.pause_menu_heartbeat((0, 0), False)
            raise
        self.sdk.logging.info("[PauseMenu] Read-only observer installed: IsPauseMenuPlaying on local PlayerTick and pause movie Start/OnTick/OnClose; no world pause/keypress inference")

    def sample(self, pc, origin):
        if self.in_sample or (self.game_thread is not None and threading.get_ident() != self.game_thread):
            return
        self.in_sample = True
        try:
            if not self.local(pc):
                return  # A remote callback must not revoke or publish the local state.
            self.game_thread = threading.get_ident()
            fn_schema(pc.Class, "IsPauseMenuPlaying", {}, {"ReturnValue": BOOL})
            active = pc.IsPauseMenuPlaying()
            if not isinstance(active, bool):
                raise RuntimeError("Unsupported IsPauseMenuPlaying return convention")
            identity = (address(pc), address(pc.Pawn))
            self.native.pause_menu_heartbeat(identity, active)
            self.pc = self.weak(pc)
            state = (identity, active)
            if state != self.last_state:
                self.sdk.logging.info(f"[PauseMenu] Movie state: active={active}, controller={identity[0]:#x}, pawn={identity[1]:#x}, origin={origin}; getter observed, headset pixels unverified")
                self.last_state = state
            self.last_error = None
        except Exception as error:
            self.native.pause_menu_heartbeat((0, 0), False)
            self.last_state = None
            if str(error) != self.last_error:
                self.sdk.logging.error(f"[PauseMenu] Observer unavailable; world-pause fallback retained: {error}")
                self.last_error = str(error)
        finally:
            self.in_sample = False

    def player_tick(self, pc, args, result, function):
        self.sample(pc, "PlayerTick")

    def menu_event(self, movie, args, result, function):
        if self.game_thread is not None and threading.get_ident() != self.game_thread:
            return
        try:
            if not self.is_a(movie, MENU):
                return
            pc = movie.wpOwner
            if pc is None and self.menu is not None and self.pc is not None:
                previous = self.menu()
                if previous is not None and address(previous) == address(movie):
                    pc = self.pc()  # OnClose may have cleared wpOwner; query, never force false.
            if pc is not None and self.local(pc):
                self.menu = self.weak(movie)
                self.sample(pc, "PauseMovie")
        except Exception as error:
            self.native.pause_menu_heartbeat((0, 0), False)
            self.sdk.logging.error(f"[PauseMenu] Movie callback failed safely: {error}")


def bootstrap():
    sdk = importlib.import_module("unrealsdk")
    try:
        native = importlib.import_module(".native_bridge", __package__) if __package__ else importlib.import_module("native_bridge")
        weak = importlib.import_module("unrealsdk.unreal").WeakPointer
        backend = PauseMenuBackend(sdk, weak, native.NativeBridge())
        backend.install()
        return backend
    except Exception as error:
        sdk.logging.error(f"[PauseMenu] Observer unavailable: {error}")
        return None
