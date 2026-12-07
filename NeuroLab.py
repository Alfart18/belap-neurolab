"""BELAP NeuroLab Desktop — Native Windows desktop launcher (WebView2 + resilient shell fallback)."""

from __future__ import annotations

import ctypes
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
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


def _setup_logging(datos_dir: Path) -> Path:
    log_path = datos_dir / "neurolab.log"
    try:
        logging.basicConfig(
            filename=str(log_path),
            filemode="w",
            level=logging.INFO,
            format="%(asctime)s [%(levelname)s] %(message)s",
            encoding="utf-8",
        )
    except Exception:
        pass
    return log_path


def _show_error_dialog(title: str, message: str):
    if sys.platform == "win32":
        try:
            ctypes.windll.user32.MessageBoxW(0, message, title, 0x10)
            return
        except Exception:
            pass
    print(f"{title}: {message}", file=sys.stderr)


def _wait_server_ready(url: str, timeout: float = 6.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1.5) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.08)
    return False


def _launch_native_webview(url: str) -> bool:
    """Launch true native desktop window using pywebview (Windows WebView2).

    Returns True if the native window ran and closed cleanly; False if unavailable.
    """
    try:
        import webview  # type: ignore
    except ImportError:
        return False

    try:
        webview.settings["ALLOW_DOWNLOADS"] = True
        webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
        webview.create_window(
            title="BELAP NeuroLab Desktop",
            url=url,
            width=1440,
            height=900,
            min_size=(1024, 680),
        )
        ico = ROOT / "assets" / "neurolab.ico"
        kwargs = {}
        if ico.is_file():
            kwargs["icon"] = str(ico)
        logging.info("Launching native WebView2 desktop window.")
        webview.start(**kwargs)
        return True
    except Exception as exc:
        logging.warning("Native pywebview launch failed, falling back to app shell: %s", exc)
        return False


def find_desktop_shell() -> str | None:
    """Locate Microsoft Edge or Google Chrome to launch in standalone app-window mode."""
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


def _wait_until_client_closes(servidor, proc: subprocess.Popen | None):
    """Keep backend alive even if Edge/Chrome exits early via Startup Boost process handoff."""
    t_launch = time.monotonic()
    handed_off = False
    try:
        while True:
            time.sleep(0.5)
            now = time.monotonic()
            elapsed = now - t_launch

            if proc is not None and proc.poll() is not None:
                # Edge/Chrome often hands off to an existing process and exits in < 4 seconds.
                if elapsed < 4.0 and not handed_off:
                    handed_off = True
                    logging.info("Browser launcher exited in %.2fs (process handoff); tracking heartbeat.", elapsed)
                elif not handed_off:
                    # Launcher stayed attached for > 4s and then closed normally.
                    if not servidor.client_seen or (now - servidor.last_client_ping) > 3.5:
                        logging.info("Attached desktop window closed cleanly.")
                        break

            # Heartbeat lifecycle tracking (active during handoff or default-browser mode)
            if handed_off or proc is None:
                if servidor.client_seen:
                    since_ping = now - servidor.last_client_ping
                    if servidor.client_closed and since_ping > 3.0:
                        logging.info("Client signaled close; shutting down local backend.")
                        break
                    if since_ping > 15.0:
                        logging.info("Client heartbeat timed out (%.1fs); shutting down.", since_ping)
                        break
                elif elapsed > 30.0:
                    logging.warning("No client connected within 30s; shutting down.")
                    break
    except KeyboardInterrupt:
        pass


def main():
    datos_dir = resolve_data_dir(ROOT)
    log_path = _setup_logging(datos_dir)
    logging.info("Starting BELAP NeuroLab Desktop (data_dir=%s)", datos_dir)

    servidor = None
    profile_dir: Path | None = None
    try:
        servidor, url = iniciar_servidor(destino=datos_dir, puerto=0, abrir=False)
        if not _wait_server_ready(url, timeout=6.0):
            raise RuntimeError("Local engine failed to respond on startup.")
        # Reset client_seen after internal readiness probe
        servidor.client_seen = False
        servidor.client_closed = False
        servidor.last_client_ping = 0.0
        logging.info("Local engine ready.")

        # 1. Preferred: True native desktop window (pywebview / WebView2, zero browser chrome)
        if _launch_native_webview(url):
            return

        # 2. Fallback: Standalone Edge/Chrome app window with unique profile + heartbeat keep-alive
        shell_exe = find_desktop_shell()
        if shell_exe:
            profile_dir = Path(tempfile.mkdtemp(prefix="belap_neurolab_shell_"))
            cmd = [
                shell_exe,
                f"--app={url}",
                "--new-window",
                "--window-size=1440,900",
                f"--user-data-dir={profile_dir}",
                "--no-first-run",
                "--disable-extensions",
                "--disable-background-mode",
            ]
            logging.info("Launching standalone app shell: %s", shell_exe)
            proc = subprocess.Popen(cmd)
            _wait_until_client_closes(servidor, proc)
        else:
            logging.info("No Edge/Chrome found; opening default browser.")
            webbrowser.open(url)
            _wait_until_client_closes(servidor, None)
    except Exception as exc:
        logging.exception("Fatal startup error")
        _show_error_dialog(
            "BELAP NeuroLab Desktop — Error al iniciar",
            f"No se pudo iniciar la aplicación:\n{exc}\n\nRegistro de diagnóstico:\n{log_path}",
        )
        raise
    finally:
        if servidor is not None:
            try:
                servidor.recorder.shutdown()
                servidor.shutdown()
                servidor.server_close()
                servidor.sesiones.cleanup()
            except Exception:
                pass
        if profile_dir is not None:
            shutil.rmtree(profile_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
