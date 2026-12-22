from __future__ import annotations

import argparse
from importlib import metadata
import shutil
import struct
import sys
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name


def _resolve_source_package(project_root: Path) -> Path:
    toolbox_pkg = project_root / "backend" / "src" / "resolve_multiversion"
    if toolbox_pkg.is_dir():
        return toolbox_pkg
    return project_root / "src" / "resolve_multiversion"


def _validate_vue_web_assets(source_package: Path) -> None:
    web_root = source_package / "web"
    index_html = web_root / "index.html"
    assets_dir = web_root / "assets"
    if not index_html.is_file() or not assets_dir.is_dir() or not any(assets_dir.iterdir()):
        raise RuntimeError(f"Built Vue web assets are missing under {web_root}; run `npm run build:frontend` first.")


SIDECAR_NAME = "resolve-mv-sidecar"
PORTABLE_PYTHON_DIR = "python"
REQUIRED_SITE_PACKAGES = ("fastapi", "uvicorn")
RUNTIME_DISTRIBUTIONS = {"fastapi": (), "uvicorn": ("standard",)}
TK_RUNTIME_FILES = (
    Path("Lib/tkinter/__init__.py"),
    Path("DLLs/_tkinter.pyd"),
    Path("DLLs/tcl86t.dll"),
    Path("DLLs/tk86t.dll"),
    Path("tcl/tcl8.6/init.tcl"),
    Path("tcl/tk8.6/tk.tcl"),
)


def build_arguments(project_root: Path, output_dir: Path) -> list[str]:
    """Return the retained PyInstaller arguments for legacy-package maintenance.

    New desktop packages use :func:`build_portable_sidecar`; keeping this
    helper avoids breaking existing internal tooling that inspects the old
    sidecar contract.
    """
    return [
        "--noconfirm",
        "--clean",
        "--windowed",
        "--onedir",
        "--name",
        SIDECAR_NAME,
        "--paths",
        str(project_root / "src"),
        "--distpath",
        str(output_dir),
        "--workpath",
        str(output_dir / ".build-work"),
        "--specpath",
        str(output_dir / ".build-spec"),
        "--collect-all",
        "resolve_multiversion",
        "--collect-all",
        "uvicorn",
        "--collect-submodules",
        "fastapi",
        "--collect-submodules",
        "starlette",
        "--collect-submodules",
        "pydantic",
        str(project_root / "scripts" / "sidecar_launcher.py"),
    ]


def _portable_python_home() -> Path:
    return Path(sys.base_prefix).resolve()


def _venv_site_packages() -> Path:
    return Path(sys.prefix).resolve() / "Lib" / "site-packages"


def validate_build_runtime() -> None:
    if sys.version_info[:2] != (3, 11) or struct.calcsize("P") != 8:
        raise RuntimeError(
            "The desktop sidecar must be built with 64-bit CPython 3.11 "
            f"(found {sys.version.split()[0]}, {struct.calcsize('P') * 8}-bit)."
        )


def _copy_ignore(directory: str, names: list[str], *, python_home: Path) -> set[str]:
    ignored = {name for name in names if name == "__pycache__" or name.endswith(".pth")}
    directory_path = Path(directory).resolve()
    if directory_path == python_home:
        ignored.update({"Doc", "include", "libs", "Scripts", "Tools"})
    elif directory_path == python_home / "Lib":
        ignored.update({"ensurepip", "idlelib", "site-packages", "test", "turtledemo", "venv"})
    return ignored


def _remove_existing_sidecar(sidecar_dir: Path, output_dir: Path) -> None:
    resolved_sidecar = sidecar_dir.resolve()
    resolved_output = output_dir.resolve()
    if not resolved_sidecar.is_relative_to(resolved_output):
        raise RuntimeError(f"Refusing to replace sidecar outside output directory: {resolved_sidecar}")
    if sidecar_dir.exists():
        shutil.rmtree(sidecar_dir)


def _runtime_distributions() -> set[str]:
    """Return the installed distribution closure needed by the HTTP sidecar."""
    pending = [(name, extra) for name, extras in RUNTIME_DISTRIBUTIONS.items() for extra in extras or (None,)]
    selected: set[str] = set()
    while pending:
        raw_name, extra = pending.pop()
        name = canonicalize_name(raw_name)
        if name in selected:
            continue
        distribution = metadata.distribution(name)
        selected.add(name)
        for raw_requirement in distribution.requires or ():
            requirement = Requirement(raw_requirement)
            if requirement.marker and not requirement.marker.evaluate({"extra": extra or ""}):
                continue
            pending.append((requirement.name, None))
    return selected


def _copy_runtime_dependencies(site_packages: Path, target: Path) -> None:
    """Copy only production dependency files, never editable paths or dev tools."""
    for name in _runtime_distributions():
        distribution = metadata.distribution(name)
        for relative_path in distribution.files or ():
            source = (site_packages / relative_path).resolve()
            if not source.is_relative_to(site_packages) or not source.is_file():
                continue
            if source.name.endswith(".pth") or "__pycache__" in source.parts:
                continue
            destination = target / source.relative_to(site_packages)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)


def validate_distribution(sidecar_dir: Path) -> Path:
    portable_python = sidecar_dir / PORTABLE_PYTHON_DIR / "python.exe"
    portable_stable_abi_dll = sidecar_dir / PORTABLE_PYTHON_DIR / "python3.dll"
    portable_versioned_dll = sidecar_dir / PORTABLE_PYTHON_DIR / "python311.dll"
    portable_stdlib = sidecar_dir / PORTABLE_PYTHON_DIR / "Lib" / "os.py"
    portable_encodings = sidecar_dir / PORTABLE_PYTHON_DIR / "Lib" / "encodings" / "__init__.py"
    portable_package = sidecar_dir / PORTABLE_PYTHON_DIR / "Lib" / "site-packages" / "resolve_multiversion" / "sidecar.py"
    portable_tk_runtime = [sidecar_dir / PORTABLE_PYTHON_DIR / relative for relative in TK_RUNTIME_FILES]
    missing_packages = [
        package
        for package in REQUIRED_SITE_PACKAGES
        if not (sidecar_dir / PORTABLE_PYTHON_DIR / "Lib" / "site-packages" / package).is_dir()
    ]
    if all(path.is_file() for path in (
        portable_python,
        portable_stable_abi_dll,
        portable_versioned_dll,
        portable_stdlib,
        portable_encodings,
        portable_package,
        *portable_tk_runtime,
    )):
        if missing_packages:
            raise RuntimeError(f"Portable sidecar is missing required site packages: {', '.join(missing_packages)}")
        return portable_python

    # Existing installations can still contain the old frozen runner while a
    # new installer is being staged. Electron uses this only if portable files
    # are absent, so upgrades remain diagnosable instead of silently failing.
    executable = sidecar_dir / f"{SIDECAR_NAME}.exe"
    runtime_dir = sidecar_dir / "_internal"
    if executable.is_file() and runtime_dir.is_dir() and any(
        path.name.lower().startswith("python3") and path.suffix.lower() == ".dll"
        for path in runtime_dir.iterdir()
    ):
        return executable

    raise RuntimeError(f"Portable Electron sidecar is incomplete: {sidecar_dir}")


def build_portable_sidecar(
    project_root: Path,
    output_dir: Path,
    *,
    python_home: Path | None = None,
    site_packages: Path | None = None,
) -> Path:
    project_root = project_root.resolve()
    output_dir = output_dir.resolve()
    python_home = (python_home or _portable_python_home()).resolve()
    site_packages = (site_packages or _venv_site_packages()).resolve()
    source_package = _resolve_source_package(project_root)

    required_inputs = {
        "CPython executable": python_home / "python.exe",
        "CPython stable ABI DLL": python_home / "python3.dll",
        "CPython versioned DLL": python_home / "python311.dll",
        "CPython standard library": python_home / "Lib" / "os.py",
        **{f"Tk runtime ({relative.as_posix()})": python_home / relative for relative in TK_RUNTIME_FILES},
        "application package": source_package / "__init__.py",
        "site packages": site_packages,
    }
    missing = [f"{label}: {path}" for label, path in required_inputs.items() if not path.exists()]
    if missing:
        raise RuntimeError("Portable sidecar build inputs are missing: " + "; ".join(missing))

    sidecar_dir = output_dir / SIDECAR_NAME
    _remove_existing_sidecar(sidecar_dir, output_dir)
    python_target = sidecar_dir / PORTABLE_PYTHON_DIR
    shutil.copytree(python_home, python_target, ignore=lambda directory, names: _copy_ignore(directory, names, python_home=python_home))
    _copy_runtime_dependencies(site_packages, python_target / "Lib" / "site-packages")
    shutil.copytree(
        source_package,
        python_target / "Lib" / "site-packages" / "resolve_multiversion",
        dirs_exist_ok=True,
        ignore=lambda directory, names: {name for name in names if name == "__pycache__" or name.endswith(".pth")},
    )
    return validate_distribution(sidecar_dir)


def build_backend_sidecar(project_root: Path, output_dir: Path) -> Path:
    project_root = project_root.resolve()
    output_dir = output_dir.resolve()
    validate_build_runtime()
    _validate_vue_web_assets(_resolve_source_package(project_root))
    output_dir.mkdir(parents=True, exist_ok=True)
    return build_portable_sidecar(project_root, output_dir)


def main() -> int:
    project_root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Build the portable Python sidecar bundled inside the Electron Windows app.")
    parser.add_argument("--output-dir", type=Path, default=project_root / "frontend" / "release" / "backend")
    args = parser.parse_args()
    executable = build_backend_sidecar(project_root, args.output_dir)
    print(f"SIDECAR {executable}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
