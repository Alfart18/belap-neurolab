"""NeuroLab Desktop — Lanzador de ventana nativa de escritorio en Windows."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import webbrowser

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.server import iniciar_servidor


def find_desktop_shell() -> str | None:
    """Busca Microsoft Edge o Google Chrome para abrir la aplicación en modo ventana nativa (--app)."""
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    for c in candidates:
        if os.path.isfile(c):
            return c
    return shutil.which("msedge") or shutil.which("chrome")


def main():
    datos_dir = ROOT / "datos_neurolab"
    servidor, url = iniciar_servidor(destino=datos_dir, puerto=0, abrir=False)
    shell_exe = find_desktop_shell()

    if shell_exe:
        profile_dir = Path(tempfile.gettempdir()) / "neurolab_desktop_profile"
        profile_dir.mkdir(parents=True, exist_ok=True)
        cmd = [
            shell_exe,
            f"--app={url}",
            "--window-size=1440,900",
            f"--user-data-dir={profile_dir}",
            "--no-first-run",
            "--disable-extensions",
        ]
        try:
            proc = subprocess.Popen(cmd)
            proc.wait()
        except KeyboardInterrupt:
            pass
        finally:
            servidor.recorder.shutdown()
            servidor.shutdown()
            servidor.server_close()
            servidor.sesiones.cleanup()
    else:
        print(f"NeuroLab Desktop activo en: {url}")
        webbrowser.open(url)
        try:
            while True:
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass
        finally:
            servidor.recorder.shutdown()
            servidor.shutdown()
            servidor.server_close()
            servidor.sesiones.cleanup()


if __name__ == "__main__":
    main()
