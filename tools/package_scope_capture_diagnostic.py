"""Package/install ONLY the opt-in SDK capture diagnostic, not physical scopes.

Never replaces the VR DLL/proxy/manifest/INI or SDK configuration. Installation
requires an explicit sdk_mods path, an absent destination, and an atomic rename
of a new hidden staging folder. No game/runtime is launched or stopped.
"""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import uuid
from datetime import datetime, timezone


MODULE = "bl1_scope_capture_diagnostic"
SOURCES = ("sdk_capture_probe.py", "sdk_component_capture_probe.py", "scope_diagnostic_entry.py", "scope_diagnostic_menu.py",
           "scope_pixel_bridge.py")
LEGACY_SOURCE = "af9766ad3e16d1971beac6cd2ad70415784db56e1b6a49218f54c53ecaff9905"
MENU_ONLY_SOURCES = {"209eea4e9d9f43cc51d1916ab9b00e5021224e8cc5206efd2f55361fc8e2ebe3",
                     "47c8d32522d8323f667b2651201869321849aa288176afe2f7304849821dd437"}
PROTECTED = ("BL1GOTYVR.dll", "BL1GOTYVR-build-info.json", "dxgi.dll", "BL1GOTYVR.ini")
INIT = '''"""Opt-in capture diagnostic, NOT working physical scopes. Default: OFF."""
from .scope_diagnostic_entry import bootstrap
from .scope_diagnostic_menu import register_menu
__version__ = "0.0.3"
_diagnostic = bootstrap()
mod = register_menu(_diagnostic)
'''
PROJECT = '''[project]
name = "bl1_scope_capture_diagnostic"
version = "0.0.3"
description = "Opt-in component/texture lifecycle diagnostic. NOT physical scopes. Default OFF."

[tool.sdkmod]
name = "VR Scope Capture Diagnostic (OFF / not scopes)"
supported_games = ["BL1E"]
coop_support = "ClientSide"
'''
README = '''# Diagnóstico de captura VR — NO son las miras físicas

Instalación separada de la DLL estable. Al iniciar el juego solo registra el
comando y botones de menu; no instala un hook por frame, crea cámaras ni activa aumentos.

Sin consola: Pausa -> Mods -> VR Scope Capture - Diagnostico (NO miras).
Pulsa primero "1. Comprobar (sin crear objetos)" y vuelve al juego.
"2. Probar captura una vez (30 s)" es el ensayo explicito, NO una mira terminada.
Activar la entrada del mod por si solo no inicia ninguna captura.

"5. Probar y guardar imagen GPU (30 s)" es otro ensayo explicito y unico:
requiere la DLL diagnostica compatible YA cargada. No carga librerias ni llama
punteros COM desconocidos; solicita que el renderizador compare una identidad
numerica con recursos propios observados. Guarda un PNG/JSON nuevo en
LOCALAPPDATA/Temp/opencode solo si completa su copia GPU asincrona. Una imagen
guardada aun requiere comprobar contenido; no se muestra en VR. No pulses 2 y
5 en la misma sesion: comparten el presupuesto de una sola asignacion.

Comandos manuales en la consola del juego:

- `bl1_scope_capture preflight`: comprueba firmas/plantillas en PlayerTick,
  sin crear objetos; después retira su hook si puede hacerlo.
- `bl1_scope_capture run`: autoriza UNA prueba de componente propio y textura
  de 256x256, solicitando 10 fps. Requiere el francotirador semiautomático y la
   mira sight1 cuyo modelo es sight2, previamente identificados.
- `bl1_scope_capture pixels`: ensayo explicito de ciclo de vida + lectura GPU,
  requiere la DLL diagnostica compatible; no sustituye el comando run normal.
- `bl1_scope_capture stop`: solicita desconexión en un PlayerTick válido.
- `bl1_scope_capture status`: escribe estado cacheado en Plugins/unrealsdk.log.

La prueba solicita stop tras 30 segundos, en el próximo PlayerTick elegible.
No es un temporizador GPU independiente: pausa/cambio de mundo puede retrasarlo.
No hay reintentos automáticos ni una segunda asignación en la misma instancia.

Se usan construct_object, la fábrica nativa de textura, SetView/SetFrameRate y
AttachComponent/DetachComponent. No se crea/destruye un actor, no se modifican
ObjectFlags, no se llama una vtable privada y no se fuerza GC ni se libera
memoria/RHI manualmente. No se mueven personaje/cámara ni se cambia el HUD.

El desmontaje deja la destrucción posterior al GC/renderizador del motor.
Que bAttached sea false NO demuestra finalización GPU ni liberación completa.
Los estados gpu_pixels_verified y gpu_retirement_verified siguen siendo false.
La prueba aún NO muestra una imagen ampliada en VR y NO calibra lente/eye relief.
Una dirección Resource no es un ID3D11Texture2D ni prueba de píxeles válidos.

Si hay fallo/cuarentena, no repitas run. Guarda el log y cierra el juego
manualmente cuando hayas terminado. El diagnóstico aún necesita prueba real;
sus tests anteriores a instalación son simulaciones, no validación del motor.

Rollback con el juego cerrado: renombra únicamente esta carpeta a un nombre
que empiece por punto (por ejemplo .bl1_scope_capture_diagnostic-disabled).
No restaures INIs históricos ni reemplaces la DLL/proxy estable.
'''


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_package(package):
    manifest = json.loads((package / "diagnostic-manifest.json").read_text(encoding="utf-8"))
    if manifest.get("kind") != "opt-in-sdk-diagnostic-not-physical-scopes" or manifest.get("module") != MODULE:
        raise ValueError("Not the explicitly selected diagnostic package")
    expected = {*SOURCES, "__init__.py", "pyproject.toml", "README.md"}
    if manifest["source_sha256"] in MENU_ONLY_SOURCES | {LEGACY_SOURCE}:
        expected.remove("scope_pixel_bridge.py")
    if manifest["source_sha256"] == LEGACY_SOURCE:
        expected.remove("scope_diagnostic_menu.py")
    actual = {path.name for path in package.iterdir() if path.name != "__pycache__"}
    cache = package / "__pycache__"
    if cache.exists() and (cache.is_symlink() or not cache.is_dir()):
        raise ValueError("Unexpected bytecode-cache path")
    if set(manifest["files"]) != expected or actual != expected | {"diagnostic-manifest.json"}:
        raise ValueError("Unexpected/missing diagnostic package files")
    for name, sha in manifest["files"].items():
        path = package / name
        if path.is_symlink() or not path.is_file() or digest(path) != sha:
            raise ValueError("Diagnostic file identity mismatch")
        if name.endswith(".py"):
            compile(path.read_bytes(), str(path), "exec")  # Syntax check, never exec/import.
    source_id = hashlib.sha256("".join(f"{name}\0{sha}\n" for name, sha in sorted(manifest["files"].items())).encode()).hexdigest()
    if source_id != manifest["source_sha256"]:
        raise ValueError("Diagnostic source digest mismatch")
    return manifest


def build_package(output, source_dir):
    if output.exists() or not output.parent.is_dir():
        raise ValueError("Build output must be a new directory in an existing parent")
    payload = {name: (source_dir / name).read_bytes() for name in SOURCES}
    payload.update({"__init__.py": INIT.encode(), "pyproject.toml": PROJECT.encode(), "README.md": README.encode()})
    for name, data in payload.items():
        if name.endswith(".py"):
            compile(data, name, "exec")
    output.mkdir()
    for name, data in payload.items():
        with (output / name).open("xb") as stream:
            stream.write(data)
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in payload.items()}
    source_id = hashlib.sha256("".join(f"{name}\0{sha}\n" for name, sha in sorted(hashes.items())).encode()).hexdigest()
    manifest = {"kind": "opt-in-sdk-diagnostic-not-physical-scopes", "module": MODULE,
                "source_sha256": source_id, "default_enabled": False,
                "startup_registers_per_frame_hook": False, "requires_manual_run_command": True,
                "vr_submission_enabled": False, "gpu_pixels_verified": False, "gpu_retirement_verified": False,
                "requested_capture": {"width": 256, "height": 256, "fps": 10, "seconds_until_stop_request": 30},
                "files": hashes}
    with (output / "diagnostic-manifest.json").open("x", encoding="utf-8") as stream:
        json.dump(manifest, stream, indent=2)
        stream.write("\n")
    verify_package(output)
    return manifest


def install_package(package, sdk_root, report_path, replace_source=None):
    manifest = verify_package(package)
    if not sdk_root.is_dir() or sdk_root.name != "sdk_mods" or report_path.exists() or not report_path.parent.is_dir():
        raise ValueError("Need an existing sdk_mods directory and new report path")
    destination = sdk_root / MODULE
    backup = None
    old_source = None
    if destination.exists():
        if replace_source is None:
            raise ValueError("Diagnostic destination already exists; no files will be overwritten")
        old_source = verify_package(destination)["source_sha256"]
        if old_source != replace_source:
            raise ValueError("Existing diagnostic is not the explicitly approved source; refusing replacement")
        backup = sdk_root / ("." + MODULE + "-backup-" + old_source[:12] + "-" + uuid.uuid4().hex)
    elif replace_source is not None:
        raise ValueError("Requested replacement source is not installed")
    binaries = sdk_root.parent / "Binaries" / "Win64"
    protected = {name: digest(binaries / name) for name in PROTECTED}
    staging = sdk_root / ("." + MODULE + "-staging-" + uuid.uuid4().hex)
    shutil.copytree(package, staging)
    verify_package(staging)
    # Preserve the entire verified old package, including generated bytecode.
    if backup is not None:
        destination.rename(backup)
    # Windows rename refuses an existing destination; never replace a user mod.
    try:
        staging.rename(destination)
    except OSError:
        if backup is not None and not destination.exists():
            backup.rename(destination)  # Undo only our own verified move.
        raise
    after = {name: digest(binaries / name) for name in PROTECTED}
    report = {"kind": "sdk-diagnostic-only-deployment", "timestamp_utc": datetime.now(timezone.utc).isoformat(),
              "destination": str(destination.resolve()), "source_sha256": manifest["source_sha256"],
              "protected_before": protected, "protected_after": after, "protected_unchanged": protected == after,
              "game_process_started_or_stopped": False, "capture_trial_executed": False,
              "physical_scopes_deployed": False, "rollback": "With game closed, rename only this new module folder to a dot-prefixed disabled name."}
    if backup is not None:
        report.update(previous_source_sha256=old_source, previous_package_backup=str(backup.resolve()))
    with report_path.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2)
        stream.write("\n")
    if protected != after:
        raise ValueError("Protected files changed concurrently; inspect retained report, do not auto-restore user files")
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--install-sdk-root", type=Path)
    parser.add_argument("--deployment-report", type=Path)
    parser.add_argument("--replace-diagnostic-source", help="Exact previously verified diagnostic SHA256 to back up and replace")
    args = parser.parse_args(argv)
    if bool(args.install_sdk_root) != bool(args.deployment_report):
        parser.error("Explicit installation requires both --install-sdk-root and --deployment-report")
    if args.replace_diagnostic_source and not args.install_sdk_root:
        parser.error("Replacement requires explicit installation")
    source = Path(__file__).resolve().parents[1] / "experiments" / "scopes"
    manifest = build_package(args.output_dir, source)
    result = {"package": str(args.output_dir), "source_sha256": manifest["source_sha256"], "diagnostic_only": True}
    if args.install_sdk_root:
        result["deployment"] = install_package(args.output_dir, args.install_sdk_root, args.deployment_report,
                                                args.replace_diagnostic_source)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
