"""Build and verify the standalone Windows 64-bit runtime for installer & portable ZIP releases."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import site
import subprocess
import sys
import tempfile
import zipfile

APP_SRC = Path(__file__).resolve().parent.parent
DEFAULT_ZIP_OUT = APP_SRC.parent / "BELAP-NeuroLab-Portable.zip"
PY_ROOT = Path(sys.prefix)
USER_SP = Path(site.getusersitepackages())

SKIP_STDLIB_DIRS = {
    "test", "tests", "idlelib", "tkinter", "turtledemo", "ensurepip",
    "pydoc_data", "venv", "__pycache__", "site-packages",
}

USER_SP_KEEP_PREFIXES = (
    "dateutil",
    "python_dateutil-",
    "packaging",
    "tzdata",
    "typing_extensions",
)


def copy_clean_tree(src: Path, dst: Path, extra_skip: set[str] | None = None):
    extra_skip = extra_skip or set()

    def _ig(d: str, names: list[str]) -> set[str]:
        bad = set()
        for n in names:
            if n in ("__pycache__",) or n.endswith((".pyc", ".pyo", ".pdb")):
                bad.add(n)
            elif Path(d) == src and n in extra_skip:
                bad.add(n)
        return bad

    shutil.copytree(src, dst, ignore=_ig, dirs_exist_ok=True)


def build_portable_dir(stage_root: Path, folder_name: str = "BELAP-NeuroLab-Portable") -> Path:
    pkg_dir = stage_root / folder_name
    if pkg_dir.exists():
        shutil.rmtree(pkg_dir)
    pkg_dir.mkdir(parents=True, exist_ok=True)

    shutil.copy2(APP_SRC / "NeuroLab.py", pkg_dir / "NeuroLab.py")
    if (APP_SRC / "LICENSE").is_file():
        shutil.copy2(APP_SRC / "LICENSE", pkg_dir / "LICENSE")
    if (APP_SRC / "assets").is_dir():
        copy_clean_tree(APP_SRC / "assets", pkg_dir / "assets")
    copy_clean_tree(APP_SRC / "backend", pkg_dir / "backend")
    copy_clean_tree(APP_SRC / "frontend", pkg_dir / "frontend")
    copy_clean_tree(APP_SRC / "libs", pkg_dir / "libs")

    (pkg_dir / "NeuroLab.vbs").write_text(
        'Set WshShell = CreateObject("WScript.Shell")\n'
        'Set FSO = CreateObject("Scripting.FileSystemObject")\n'
        'AppDir = FSO.GetParentFolderName(WScript.ScriptFullName)\n'
        'PyExe = AppDir & "\\runtime\\pythonw.exe"\n'
        'WshShell.CurrentDirectory = AppDir\n'
        'WshShell.Run """" & PyExe & """ -I """ & AppDir & "\\NeuroLab.py""", 0, False\n',
        encoding="utf-8",
    )
    (pkg_dir / "NeuroLab.bat").write_text(
        "@echo off\n"
        "title BELAP NeuroLab Desktop\n"
        'cd /d "%~dp0"\n'
        '"%~dp0runtime\\python.exe" -I "%~dp0NeuroLab.py"\n'
        "if errorlevel 1 pause\n",
        encoding="utf-8",
    )
    (pkg_dir / "README_PORTABLE.txt").write_text(
        "BELAP NEUROLAB DESKTOP — STANDALONE PORTABLE EDITION (WINDOWS 64-BIT)\n"
        "=====================================================================\n\n"
        "No Python installation or internet connection is required.\n\n"
        "HOW TO RUN:\n"
        "1. Extract this entire folder to a writable location (do not launch inside the ZIP).\n"
        "2. Double-click NeuroLab.vbs (desktop window without console).\n"
        "   For diagnostic logs, launch NeuroLab.bat.\n\n"
        "SUPPORTED HARDWARE:\n"
        "- Bitbrain Diadem (12 ch), Versatile EEG (32 ch) & Bitbrain Ring (EDA/BVP/ACC):\n"
        "  Pair via Windows Bluetooth, enable LSL streaming in Bitbrain SennsLite,\n"
        "  then click 'Buscar streams LSL' inside NeuroLab.\n"
        "- Tobii Pro Spark (60 Hz): connect via USB (LSL bridge or TSV import).\n"
        "- Tobii Pro Glasses 3: connect via Wi-Fi/LAN or drop the recording folder.\n",
        encoding="utf-8",
    )

    rt = pkg_dir / "runtime"
    rt.mkdir(parents=True, exist_ok=True)
    for fname in (
        "python.exe", "pythonw.exe", "python3.dll", "python315.dll",
        "python314.dll", "python313.dll", "python312.dll", "python311.dll", "python310.dll",
        "vcruntime140.dll", "vcruntime140_1.dll", "LICENSE.txt",
    ):
        src_f = PY_ROOT / fname
        if src_f.is_file():
            shutil.copy2(src_f, rt / fname)

    copy_clean_tree(PY_ROOT / "DLLs", rt / "DLLs", extra_skip={"_tkinter.pyd", "tcl86t.dll", "tk86t.dll"})
    copy_clean_tree(PY_ROOT / "Lib", rt / "Lib", extra_skip=SKIP_STDLIB_DIRS)

    dst_sp = rt / "Lib" / "site-packages"
    dst_sp.mkdir(parents=True, exist_ok=True)

    sys_sp = PY_ROOT / "Lib" / "site-packages"
    for item in sys_sp.iterdir():
        if item.name.startswith("pip") or item.name in ("__pycache__", "README.txt"):
            continue
        target = dst_sp / item.name
        if item.is_dir():
            copy_clean_tree(item, target, extra_skip={"tests", "test"})
        else:
            shutil.copy2(item, target)

    if USER_SP.is_dir():
        for item in USER_SP.iterdir():
            if not any(item.name.startswith(p) for p in USER_SP_KEEP_PREFIXES):
                continue
            target = dst_sp / item.name
            if item.is_dir():
                copy_clean_tree(item, target, extra_skip={"tests", "test"})
            else:
                shutil.copy2(item, target)

    return pkg_dir


def verify_isolated_portable(pkg_dir: Path):
    py_exe = pkg_dir / "runtime" / "python.exe"
    assert py_exe.is_file(), "Missing runtime/python.exe"
    test_code = (
        "import json, sys, tempfile, urllib.request\n"
        "from pathlib import Path\n"
        "root = Path(sys.argv[1]).resolve()\n"
        "sys.path.insert(0, str(root))\n"
        "import numpy, pandas, PIL, plotly, openpyxl, fpdf\n"
        "try:\n"
        "    import webview\n"
        "except ImportError:\n"
        "    pass\n"
        "from backend.server import iniciar_servidor\n"
        "with tempfile.TemporaryDirectory() as td:\n"
        "    srv, url = iniciar_servidor(destino=td, puerto=0, abrir=False, usar_token=True)\n"
        "    try:\n"
        "        with urllib.request.urlopen(url, timeout=10) as r:\n"
        "            assert r.status == 200\n"
        "    finally:\n"
        "        srv.recorder.shutdown(); srv.shutdown(); srv.server_close(); srv.sesiones.cleanup()\n"
        "print('ISOLATED_PORTABLE_OK')\n"
    )
    clean_env = {
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", r"C:\Windows"),
        "COMSPEC": os.environ.get("COMSPEC", r"C:\Windows\System32\cmd.exe"),
        "TEMP": os.environ.get("TEMP", tempfile.gettempdir()),
        "TMP": os.environ.get("TMP", tempfile.gettempdir()),
        "PATH": r"C:\Windows\System32;C:\Windows",
    }
    proc = subprocess.run([str(py_exe), "-I", "-c", test_code, str(pkg_dir)], env=clean_env, capture_output=True, text=True, timeout=35)
    if proc.returncode != 0 or "ISOLATED_PORTABLE_OK" not in proc.stdout:
        raise RuntimeError(f"Isolated runtime check failed:\n{proc.stdout}\n{proc.stderr}")
    print("[OK] Isolated runtime verification PASSED.")


def zip_directory(pkg_dir: Path, zip_path: Path):
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for p in sorted(pkg_dir.rglob("*")):
            if p.is_file():
                zf.write(p, arcname=str(Path(pkg_dir.name) / p.relative_to(pkg_dir)))
    print(f"[OK] Portable ZIP generated: {zip_path} ({zip_path.stat().st_size / (1024 * 1024):.1f} MB)")


def main():
    parser = argparse.ArgumentParser(description="Build standalone Windows runtime & portable ZIP for BELAP NeuroLab.")
    parser.add_argument("--stage-dir", type=str, default="", help="Keep verified staged runtime inside this directory.")
    parser.add_argument("--zip-out", type=str, default=str(DEFAULT_ZIP_OUT), help="Output path for the portable ZIP.")
    parser.add_argument("--no-zip", action="store_true", help="Skip ZIP generation (only build & verify staged runtime).")
    args = parser.parse_args()

    if args.stage_dir:
        stage_root = Path(args.stage_dir).resolve()
        stage_root.mkdir(parents=True, exist_ok=True)
        pkg_dir = build_portable_dir(stage_root, folder_name="BELAP-NeuroLab")
        verify_isolated_portable(pkg_dir)
        if not args.no_zip:
            zip_directory(pkg_dir, Path(args.zip_out).resolve())
    else:
        with tempfile.TemporaryDirectory(prefix="belap_portable_build_") as td:
            pkg_dir = build_portable_dir(Path(td))
            verify_isolated_portable(pkg_dir)
            if not args.no_zip:
                zip_directory(pkg_dir, Path(args.zip_out).resolve())


if __name__ == "__main__":
    main()
