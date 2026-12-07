"""BELAP NeuroLab Desktop — Native Windows desktop launcher."""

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


def _is_dir_writable(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".write_probe.tmp"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def resolve_data_dir(app_root: Path | None = None, user_home: Path | None = None) -> Path:
    """Resolve writable workspace directory for recordings, SQLite DB, and reports.

    Priority:
    1. Explicit `NEUROLAB_DATA_DIR` environment variable.
    2. Installed mode (`.installed` marker or Program Files / LocalAppData Programs):
       `~/Documents/BELAP_NeuroLab` -> `%LOCALAPPDATA%/BELAP_NeuroLab` -> temp fallback.
    3. Portable / developer checkout mode: `<app_root>/datos_neurolab`.
    """
    env_dir = (os.environ.get("NEUROLAB_DATA_DIR") or "").strip()
    if env_dir:
        out = Path(env_dir).expanduser().resolve()
        out.mkdir(parents=True, exist_ok=True)
        return out

    base = Path(app_root or ROOT).resolve()
    base_low = str(base).lower()
    is_installed = (
        (base / ".installed").is_file()
        or "\\program files" in base_low
        or "\\appdata\\local\\programs\\" in base_low
    )

    if is_installed or not _is_dir_writable(base):
        home_dir = Path(user_home).resolve() if user_home is not None else Path.home()
        candidates = [home_dir / "Documents" / "BELAP_NeuroLab"]
        if user_home is None and os.environ.get("LOCALAPPDATA"):
            candidates.append(Path(os.environ["LOCALAPPDATA"]) / "BELAP_NeuroLab")
        candidates.append(Path(tempfile.gettempdir()) / "BELAP_NeuroLab")
        for cand in candidates:
            if _is_dir_writable(cand):
                return cand
        return candidates[-1]

    local_data = base / "datos_neurolab"
    local_data.mkdir(parents=True, exist_ok=True)
    return local_data


def find_desktop_shell() -> str | None:
    """Locate Microsoft Edge or Google Chrome to launch the app in native window mode (--app)."""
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
    datos_dir = resolve_data_dir(ROOT)
    servidor, url = iniciar_servidor(destino=datos_dir, puerto=0, abrir=False)
    shell_exe = find_desktop_shell()

    if shell_exe:
        profile_dir = Path(tempfile.gettempdir()) / "belap_neurolab_profile"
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
        print(f"BELAP NeuroLab Desktop active at: {url}")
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
