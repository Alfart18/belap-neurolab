"""Construye y verifica el paquete autocontenido `NeuroLab_BELAP_Portable.zip` para Windows 64-bit."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import site
import subprocess
import sys
import tempfile
import zipfile

APP_SRC = Path(__file__).resolve().parent.parent
ZIP_OUT = APP_SRC.parent / "NeuroLab_BELAP_Portable.zip"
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


def build_portable_dir(stage_root: Path) -> Path:
    pkg_dir = stage_root / "NeuroLab_BELAP_Portable"
    pkg_dir.mkdir(parents=True, exist_ok=True)

    shutil.copy2(APP_SRC / "NeuroLab.py", pkg_dir / "NeuroLab.py")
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
        "title NeuroLab Desktop - BELAP\n"
        'cd /d "%~dp0"\n'
        '"%~dp0runtime\\python.exe" -I "%~dp0NeuroLab.py"\n'
        "if errorlevel 1 pause\n",
        encoding="utf-8",
    )
    (pkg_dir / "LEEME_LAPTOP.txt").write_text(
        "NEUROLAB DESKTOP - BELAP (VERSION PORTABLE AUTOCONTENIDA)\n"
        "=========================================================\n\n"
        "NO necesitas instalar Python, ni librerias, ni tener internet.\n\n"
        "COMO USAR EN LA LAPTOP DEL LABORATORIO (Windows 10/11 64-bit):\n"
        "1. Descomprime esta carpeta completa (ej. en tu Escritorio).\n"
        "   IMPORTANTE: No ejecutes el programa directamente desde dentro del ZIP.\n"
        "2. Haz doble clic en:  NeuroLab.vbs\n"
        "   (Se abrira como ventana de escritorio sin consola negra).\n"
        "   Si deseas ver mensajes tecnicos, abre: NeuroLab.bat\n\n"
        "CONEXION DE EQUIPOS BELAP:\n"
        "- Bitbrain Diadem (12 ch), Versatile (32 ch) y Ring (EDA/BVP/ACC):\n"
        "  Empareja por Bluetooth en Windows, abre Bitbrain SennsLite y activa\n"
        "  la transmision LSL. Luego en NeuroLab pulsa 'Buscar streams LSL'.\n"
        "- Tobii Pro Spark (60 Hz): conecta por USB y calibra en Tobii Pro Eye\n"
        "  Tracker Manager (soporta puente LSL o importacion directa de .tsv).\n"
        "- Tobii Pro Glasses 3: conecta por Wi-Fi/LAN o arrastra la carpeta de grabacion.\n",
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
    assert py_exe.is_file(), "Falta runtime/python.exe"
    test_code = (
        "import json, sys, tempfile, urllib.request\n"
        "from pathlib import Path\n"
        "root = Path(sys.argv[1]).resolve()\n"
        "sys.path.insert(0, str(root))\n"
        "import numpy, pandas, PIL, plotly, openpyxl, fpdf\n"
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
        raise RuntimeError(f"Fallo prueba aislada:\n{proc.stdout}\n{proc.stderr}")
    print("[OK] Verificación en entorno aislado PASS.")


def zip_directory(pkg_dir: Path, zip_path: Path):
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for p in sorted(pkg_dir.rglob("*")):
            if p.is_file():
                zf.write(p, arcname=str(Path(pkg_dir.name) / p.relative_to(pkg_dir)))
    print(f"[OK] ZIP generado: {zip_path} ({zip_path.stat().st_size / (1024 * 1024):.1f} MB)")


def main():
    with tempfile.TemporaryDirectory(prefix="belap_portable_build_") as td:
        pkg_dir = build_portable_dir(Path(td))
        verify_isolated_portable(pkg_dir)
        zip_directory(pkg_dir, ZIP_OUT)


if __name__ == "__main__":
    main()
