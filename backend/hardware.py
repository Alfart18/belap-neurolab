"""Detección real de hardware local en Windows y perfiles oficiales del laboratorio BELAP:
- Bitbrain Diadem (12 canales secos 10-10 + IMU 9 ejes, 256 SPS, 24 bits)
- Bitbrain Ring (EDA 0.1-100 uS, BVP/PPG 0-250 bpm, ACC 3 ejes +-4G, 32 SPS, 16 bits)
- Bitbrain Versatile EEG (32 canales semi-secos + IMU 9 ejes + trigger digital 1 bit, 256 SPS)
- Tobii Pro Screen-Based (Spark 60 Hz, Fusion 60/120/250 Hz, Spectrum 300/600/1200 Hz)
- Tobii Pro Glasses 3 (wearable 50/100 Hz vía LAN/JSONL)

Detección híbrida ultrarrápida y confiable en Windows:
1. API nativa Win32 Bluetooth (`Bthprops.cpl`: radios + dispositivos emparejados/conectados).
2. Registro de Windows (`winreg`: adaptadores clase Bluetooth, dispositivos BTHPORT, SERIALCOMM, USB Tobii VID_2104).
3. Respaldo `Get-PnpDevice -Class Bluetooth,Ports -PresentOnly` (sin barridos lentos WMI).
4. Detección de procesos puente activos (`SennsLite`, `TobiiProEyeTrackerManager`).
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import socket
import subprocess
import sys
import urllib.request

# Montaje exacto Bitbrain Versatile EEG 32 canales (Pre-pRRocessing.ipynb del laboratorio)
BITBRAIN_32_CH = [
    "Fp1", "Fpz", "Fp2", "AF3", "AF4", "F7", "F3", "Fz", "F4", "F8",
    "FC5", "FC1", "FC2", "FC6", "T7", "C3", "Cz", "C4", "T8", "CP5",
    "CP1", "CP2", "CP6", "P7", "P3", "Pz", "P4", "P8", "POz", "O1",
    "Oz", "O2",
]

# Montaje oficial verificado Bitbrain Diadem 12 canales (ficha técnica Bitbrain: 10-10)
# REF: A1 | GND/DRL: Fpz | Sin electrodos de línea media (Fz, Cz, Pz)
BITBRAIN_12_CH = [
    "AF7", "Fp1", "Fp2", "AF8", "F3", "F4",
    "P3", "P4", "PO7", "O1", "O2", "PO8",
]

# Canales oficiales verificados Bitbrain Ring (32 SPS, 16 bits, DC-16 Hz)
# Nota: la ficha estándar oficial no incluye canal de temperatura cutánea.
BITBRAIN_RING_CH = ["EDA_uS", "BVP", "ACC_X", "ACC_Y", "ACC_Z"]

HARDWARE_PROFILES = {
    "bitbrain_12": {
        "id": "bitbrain_12",
        "vendor": "Bitbrain",
        "category": "EEG",
        "name": "Bitbrain Diadem (12 canales)",
        "channels": BITBRAIN_12_CH,
        "channel_count": 12,
        "reference": "A1",
        "ground": "Fpz (DRL)",
        "nominal_srate": 256,
        "resolution_bits": 24,
        "bandwidth_hz": [0.0, 40.0],
        "extra_sensors": ["IMU 9 ejes (ACC, GYR, MAG)"],
        "connection": "Bluetooth 2.1 + EDR / MicroSD 8 GB",
        "montage": "diadem_1010",
        "has_midline": False,
        "integration": "LSL (vía SennsLite / Programming Platform) o Bitbrain C SDK",
    },
    "bitbrain_32": {
        "id": "bitbrain_32",
        "vendor": "Bitbrain",
        "category": "EEG",
        "name": "Bitbrain Versatile EEG (32 canales)",
        "channels": BITBRAIN_32_CH,
        "channel_count": 32,
        "reference": "A1/A2",
        "ground": "DRL",
        "nominal_srate": 256,
        "resolution_bits": 24,
        "bandwidth_hz": [0.0, 70.0],
        "extra_sensors": ["IMU 9 ejes", "Entrada digital / fotodiodo 1 bit"],
        "connection": "Bluetooth 2.1 + EDR / MicroSD 8 GB",
        "montage": "colin27_1005",
        "has_midline": True,
        "integration": "LSL (vía SennsLite / Programming Platform) o Bitbrain C SDK",
    },
    "bitbrain_ring": {
        "id": "bitbrain_ring",
        "vendor": "Bitbrain",
        "category": "Biosignal",
        "name": "Bitbrain Ring (EDA · BVP · ACC)",
        "channels": BITBRAIN_RING_CH,
        "channel_count": 5,
        "nominal_srate": 32,
        "resolution_bits": 16,
        "bandwidth_hz": [0.0, 16.0],
        "ranges": {"EDA": "0.1–100 µS", "BVP": "0–250 bpm", "ACC": "±4G"},
        "extra_sensors": ["Acelerómetro 3 ejes (±4G)"],
        "connection": "Bluetooth 2.1 + EDR / MicroSD 8 GB",
        "integration": "LSL (vía SennsLite / Programming Platform) o Bitbrain C SDK",
        "notes": "Sin sensor de temperatura en ficha estándar. 32 SPS adecuado para EDA/SCR y HR; HRV de alta frecuencia sujeta a resolución temporal de 31.25 ms.",
    },
    "tobii_spark": {
        "id": "tobii_spark",
        "vendor": "Tobii Pro",
        "category": "EyeTracking",
        "name": "Tobii Pro Spark (Pantalla)",
        "supported_rates_hz": [33, 60],
        "nominal_srate": 60,
        "accuracy_deg": 0.45,
        "precision_rms_deg": 0.26,
        "eye_openness": False,
        "ttl_hardware": False,
        "connection": "USB único",
        "integration": "Tobii Pro SDK (C DLL / puente LSL) o importación TSV Tobii Pro Lab",
    },
    "tobii_fusion": {
        "id": "tobii_fusion",
        "vendor": "Tobii Pro",
        "category": "EyeTracking",
        "name": "Tobii Pro Fusion (Pantalla)",
        "supported_rates_hz": [60, 120, 250],
        "nominal_srate": 120,
        "accuracy_deg": 0.30,
        "precision_rms_deg": 0.04,
        "eye_openness": True,
        "eye_openness_max_hz": 120,
        "ttl_hardware": False,
        "connection": "USB Type-C",
        "integration": "Tobii Pro SDK (C DLL / puente LSL) o importación TSV Tobii Pro Lab",
    },
    "tobii_spectrum": {
        "id": "tobii_spectrum",
        "vendor": "Tobii Pro",
        "category": "EyeTracking",
        "name": "Tobii Pro Spectrum (Pantalla)",
        "supported_rates_hz": [300, 600, 1200],
        "nominal_srate": 600,
        "accuracy_deg": 0.30,
        "precision_rms_deg": 0.01,
        "eye_openness": True,
        "ttl_hardware": True,
        "ttl_bits": 8,
        "connection": "Ethernet / USB",
        "integration": "Tobii Pro SDK (C DLL / puente LSL) + TTL 8-bit (<50 µs) o importación TSV",
    },
    "tobii_g3": {
        "id": "tobii_g3",
        "vendor": "Tobii Pro",
        "category": "EyeTracking",
        "name": "Tobii Pro Glasses 3 (Wearable)",
        "supported_rates_hz": [50, 100],
        "nominal_srate": 50,
        "eye_openness": False,
        "ttl_hardware": True,
        "connection": "Wi-Fi / Ethernet LAN (192.168.75.51)",
        "integration": "Carpeta JSONL/MP4 + verificación LAN REST",
    },
}


def _classify_bt_tag(name: str) -> str:
    low = name.lower()
    if any(k in low for k in ("bitbrain", "diadem", "versatile", "ring", "hero")):
        return "Bitbrain"
    if "tobii" in low:
        return "Tobii"
    if any(k in low for k in (
        "radio", "adapter", "adaptador", "intel", "realtek", "mediatek",
        "qualcomm", "broadcom", "atheros", "enumerator", "enumerador", "bluetooth",
    )):
        return "Adaptador"
    return "Dispositivo"


def _fmt_bt_addr(addr_int: int) -> str:
    b = int(addr_int).to_bytes(8, "little")[:6][::-1]
    return ":".join(f"{x:02X}" for x in b)


def _scan_win32_bluetooth() -> tuple[list[dict], list[dict]]:
    """Consulta radios y dispositivos Bluetooth mediante Win32 Bthprops.cpl (< 20 ms)."""
    if sys.platform != "win32":
        return [], []
    radios: list[dict] = []
    devices: list[dict] = []
    try:
        class BLUETOOTH_FIND_RADIO_PARAMS(ctypes.Structure):
            _fields_ = [("dwSize", wintypes.DWORD)]

        class BLUETOOTH_RADIO_INFO(ctypes.Structure):
            _fields_ = [
                ("dwSize", wintypes.DWORD),
                ("address", ctypes.c_uint64),
                ("szName", wintypes.WCHAR * 248),
                ("ulClassofDevice", wintypes.ULONG),
                ("lmpSubversion", wintypes.USHORT),
                ("manufacturer", wintypes.USHORT),
            ]

        class BLUETOOTH_DEVICE_SEARCH_PARAMS(ctypes.Structure):
            _fields_ = [
                ("dwSize", wintypes.DWORD),
                ("fReturnAuthenticated", wintypes.BOOL),
                ("fReturnRemembered", wintypes.BOOL),
                ("fReturnUnknown", wintypes.BOOL),
                ("fReturnConnected", wintypes.BOOL),
                ("fIssueInquiry", wintypes.BOOL),
                ("cTimeoutMultiplier", ctypes.c_ubyte),
                ("hRadio", wintypes.HANDLE),
            ]

        class SYSTEMTIME(ctypes.Structure):
            _fields_ = [
                ("wYear", wintypes.WORD), ("wMonth", wintypes.WORD), ("wDayOfWeek", wintypes.WORD),
                ("wDay", wintypes.WORD), ("wHour", wintypes.WORD), ("wMinute", wintypes.WORD),
                ("wSecond", wintypes.WORD), ("wMilliseconds", wintypes.WORD),
            ]

        class BLUETOOTH_DEVICE_INFO(ctypes.Structure):
            _fields_ = [
                ("dwSize", wintypes.DWORD),
                ("Address", ctypes.c_uint64),
                ("ulClassofDevice", wintypes.ULONG),
                ("fConnected", wintypes.BOOL),
                ("fRemembered", wintypes.BOOL),
                ("fAuthenticated", wintypes.BOOL),
                ("stLastSeen", SYSTEMTIME),
                ("stLastUsed", SYSTEMTIME),
                ("szName", wintypes.WCHAR * 248),
            ]

        bth = ctypes.WinDLL("Bthprops.cpl")
        k32 = ctypes.WinDLL("kernel32.dll")
        bth.BluetoothFindFirstRadio.argtypes = [ctypes.POINTER(BLUETOOTH_FIND_RADIO_PARAMS), ctypes.POINTER(wintypes.HANDLE)]
        bth.BluetoothFindFirstRadio.restype = wintypes.HANDLE
        bth.BluetoothFindNextRadio.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.HANDLE)]
        bth.BluetoothFindNextRadio.restype = wintypes.BOOL
        bth.BluetoothFindRadioClose.argtypes = [wintypes.HANDLE]
        bth.BluetoothFindRadioClose.restype = wintypes.BOOL
        bth.BluetoothGetRadioInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(BLUETOOTH_RADIO_INFO)]
        bth.BluetoothGetRadioInfo.restype = wintypes.DWORD
        bth.BluetoothFindFirstDevice.argtypes = [ctypes.POINTER(BLUETOOTH_DEVICE_SEARCH_PARAMS), ctypes.POINTER(BLUETOOTH_DEVICE_INFO)]
        bth.BluetoothFindFirstDevice.restype = wintypes.HANDLE
        bth.BluetoothFindNextDevice.argtypes = [wintypes.HANDLE, ctypes.POINTER(BLUETOOTH_DEVICE_INFO)]
        bth.BluetoothFindNextDevice.restype = wintypes.BOOL
        bth.BluetoothFindDeviceClose.argtypes = [wintypes.HANDLE]
        bth.BluetoothFindDeviceClose.restype = wintypes.BOOL
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.CloseHandle.restype = wintypes.BOOL

        rp = BLUETOOTH_FIND_RADIO_PARAMS(dwSize=ctypes.sizeof(BLUETOOTH_FIND_RADIO_PARAMS))
        h_radio = wintypes.HANDLE()
        h_find = bth.BluetoothFindFirstRadio(ctypes.byref(rp), ctypes.byref(h_radio))
        if h_find:
            try:
                while True:
                    if h_radio.value:
                        ri = BLUETOOTH_RADIO_INFO(dwSize=ctypes.sizeof(BLUETOOTH_RADIO_INFO))
                        res = bth.BluetoothGetRadioInfo(h_radio, ctypes.byref(ri))
                        if res == 0:
                            radios.append({
                                "name": str(ri.szName or "Adaptador Bluetooth Windows").strip(),
                                "mac": _fmt_bt_addr(ri.address),
                                "status": "OK",
                                "category": "Adaptador",
                                "device_id": f"BTH_RADIO_{_fmt_bt_addr(ri.address)}",
                            })
                        k32.CloseHandle(h_radio)
                    h_radio = wintypes.HANDLE()
                    if not bth.BluetoothFindNextRadio(h_find, ctypes.byref(h_radio)):
                        break
            finally:
                bth.BluetoothFindRadioClose(h_find)

        sp = BLUETOOTH_DEVICE_SEARCH_PARAMS(
            dwSize=ctypes.sizeof(BLUETOOTH_DEVICE_SEARCH_PARAMS),
            fReturnAuthenticated=True,
            fReturnRemembered=True,
            fReturnUnknown=False,
            fReturnConnected=True,
            fIssueInquiry=False,
            cTimeoutMultiplier=0,
            hRadio=None,
        )
        di = BLUETOOTH_DEVICE_INFO(dwSize=ctypes.sizeof(BLUETOOTH_DEVICE_INFO))
        h_dev = bth.BluetoothFindFirstDevice(ctypes.byref(sp), ctypes.byref(di))
        if h_dev:
            try:
                while True:
                    dname = str(di.szName or "").strip() or f"Dispositivo BT ({_fmt_bt_addr(di.Address)})"
                    mac = _fmt_bt_addr(di.Address)
                    status = "Conectado" if di.fConnected else ("Emparejado" if (di.fRemembered or di.fAuthenticated) else "Detectado")
                    tag = _classify_bt_tag(dname)
                    if tag == "Adaptador":
                        tag = "Dispositivo"
                    devices.append({
                        "name": dname,
                        "mac": mac,
                        "status": status,
                        "connected": bool(di.fConnected),
                        "category": tag,
                        "device_id": f"BTH_{mac}",
                    })
                    di = BLUETOOTH_DEVICE_INFO(dwSize=ctypes.sizeof(BLUETOOTH_DEVICE_INFO))
                    if not bth.BluetoothFindNextDevice(h_dev, ctypes.byref(di)):
                        break
            finally:
                bth.BluetoothFindDeviceClose(h_dev)
    except Exception:
        pass
    return radios, devices


def _scan_windows_registry() -> dict:
    """Lee adaptadores BT instalados, dispositivos BT, puertos COM y USB Tobii directo del Registro (< 10 ms)."""
    out = {"bt_adapters": [], "bt_paired": [], "ports": [], "tobii_usb": []}
    if sys.platform != "win32":
        return out
    try:
        import winreg
    except ImportError:
        return out

    # 1. Adaptadores Bluetooth instalados (Class GUID oficial de Windows)
    bt_cls = r"SYSTEM\CurrentControlSet\Control\Class\{e0cbf06c-cd8b-4647-bb8a-263b43f0f974}"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, bt_cls) as k:
            i = 0
            while True:
                try:
                    sub = winreg.EnumKey(k, i)
                    i += 1
                    if not sub.isdigit():
                        continue
                    with winreg.OpenKey(k, sub) as sk:
                        desc, _ = winreg.QueryValueEx(sk, "DriverDesc")
                        desc_s = str(desc or "").strip()
                        if desc_s and "enumerator" not in desc_s.lower() and "enumerador" not in desc_s.lower():
                            out["bt_adapters"].append({
                                "name": desc_s,
                                "status": "Instalado",
                                "category": "Adaptador",
                                "device_id": f"REG_BT_{sub}",
                            })
                except OSError:
                    break
    except OSError:
        pass

    # 2. Dispositivos Bluetooth registrados en BTHPORT (respaldo si Bthprops no devuelve nombres)
    bth_devs = r"SYSTEM\CurrentControlSet\Services\BTHPORT\Parameters\Devices"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, bth_devs) as k:
            i = 0
            while True:
                try:
                    mac_hex = winreg.EnumKey(k, i)
                    i += 1
                    with winreg.OpenKey(k, mac_hex) as sk:
                        name_val = None
                        try:
                            raw_n, _ = winreg.QueryValueEx(sk, "Name")
                            if isinstance(raw_n, bytes):
                                name_val = raw_n.rstrip(b"\x00").decode("utf-8", errors="replace").strip()
                            elif raw_n:
                                name_val = str(raw_n).strip()
                        except OSError:
                            pass
                        if name_val:
                            mac_fmt = ":".join(mac_hex[j : j + 2].upper() for j in range(0, min(12, len(mac_hex)), 2))
                            tag = _classify_bt_tag(name_val)
                            if tag == "Adaptador":
                                tag = "Dispositivo"
                            out["bt_paired"].append({
                                "name": name_val,
                                "mac": mac_fmt,
                                "status": "Emparejado",
                                "category": tag,
                                "device_id": f"BTHPORT_{mac_hex}",
                            })
                except OSError:
                    break
    except OSError:
        pass

    # 3. Puertos COM activos en kernel Windows
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DEVICEMAP\SERIALCOMM") as k:
            i = 0
            while True:
                try:
                    drv_name, com_port, _ = winreg.EnumValue(k, i)
                    i += 1
                    out["ports"].append({
                        "name": f"{com_port} ({str(drv_name).split(chr(92))[-1]})",
                        "port": str(com_port),
                        "status": "OK",
                        "device_id": str(drv_name),
                    })
                except OSError:
                    break
    except OSError:
        pass

    # 4. Dispositivos USB Tobii (VID_2104)
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Enum\USB") as uk:
            i = 0
            while True:
                try:
                    sub = winreg.EnumKey(uk, i)
                    i += 1
                    if "VID_2104" not in sub.upper():
                        continue
                    with winreg.OpenKey(uk, sub) as vk:
                        j = 0
                        while True:
                            try:
                                inst = winreg.EnumKey(vk, j)
                                j += 1
                                with winreg.OpenKey(vk, inst) as ik:
                                    fname = None
                                    for val_n in ("FriendlyName", "DeviceDesc"):
                                        try:
                                            v, _ = winreg.QueryValueEx(ik, val_n)
                                            if v:
                                                fname = str(v).split(";")[-1].strip()
                                                break
                                        except OSError:
                                            pass
                                    out["tobii_usb"].append({
                                        "name": fname or f"Tobii USB ({sub})",
                                        "status": "Registrado",
                                        "device_id": f"USB\\{sub}\\{inst}",
                                    })
                            except OSError:
                                break
                except OSError:
                    break
    except OSError:
        pass

    return out


def _scan_pnp_powershell() -> tuple[list[dict], list[dict], str | None]:
    """Complemento rápido vía Get-PnpDevice -PresentOnly para dispositivos presentes (BLE y nombres COM)."""
    if sys.platform != "win32":
        return [], [], None
    ps_script = (
        "$p = @(Get-PnpDevice -Class Bluetooth,Ports -PresentOnly -ErrorAction SilentlyContinue | "
        "Select-Object FriendlyName, Status, Class, InstanceId); "
        "$p | ConvertTo-Json -Depth 2"
    )
    bt_out: list[dict] = []
    ports_out: list[dict] = []
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        raw = (proc.stdout or "").strip()
        if not raw:
            return bt_out, ports_out, None
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            parsed = [parsed]
        for d in parsed or []:
            name = str(d.get("FriendlyName") or "").strip()
            cls = str(d.get("Class") or "").strip()
            status = str(d.get("Status") or "OK").strip()
            iid = str(d.get("InstanceId") or "").strip()
            if not name:
                continue
            if cls == "Ports":
                ports_out.append({"name": name, "status": status, "device_id": iid})
            elif cls == "Bluetooth":
                bt_out.append({
                    "name": name,
                    "status": status,
                    "category": _classify_bt_tag(name),
                    "device_id": iid,
                })
        return bt_out, ports_out, None
    except Exception as exc:
        return bt_out, ports_out, str(exc)


def scan_helper_processes() -> dict:
    """Detecta si el software puente de los fabricantes (Bitbrain SennsLite / Tobii) está activo en Windows."""
    res = {"sennslite_running": False, "tobii_manager_running": False}
    if sys.platform != "win32":
        return res
    try:
        proc = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            timeout=3,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        txt = (proc.stdout or "").lower()
        res["sennslite_running"] = any(k in txt for k in ("sennslite", "sennslab", "bitbrain"))
        res["tobii_manager_running"] = any(k in txt for k in ("tobiiproeyetrackermanager", "tobii.eyetracking", "tobiiservice"))
    except Exception:
        pass
    return res


def scan_windows_hardware(include_pnp_fallback: bool = True) -> dict:
    """Escaneo real completo y rápido de hardware local en Windows (0 simulaciones)."""
    win32_radios, win32_devs = _scan_win32_bluetooth()
    reg = _scan_windows_registry()
    procs = scan_helper_processes()

    pnp_bt, pnp_ports, pnp_err = ([], [], None)
    if include_pnp_fallback:
        pnp_bt, pnp_ports, pnp_err = _scan_pnp_powershell()

    # Unificar dispositivos Bluetooth sin duplicar radios ni emparejados
    seen_bt: dict[str, dict] = {}
    for item in [*win32_radios, *win32_devs, *reg["bt_adapters"], *reg["bt_paired"], *pnp_bt]:
        key = item["name"].strip().lower()
        if not key:
            continue
        prev = seen_bt.get(key)
        if prev is None or (prev.get("status") in ("Instalado", "Emparejado") and item.get("status") in ("OK", "Conectado")):
            seen_bt[key] = item

    bluetooth = list(seen_bt.values())

    # Unificar puertos COM (preferir nombres amigables de PnP cuando existan)
    ports_by_com: dict[str, dict] = {}
    for p in reg["ports"]:
        ports_by_com[p.get("port", p["name"]).upper()] = p
    for p in pnp_ports:
        # Buscar "(COMx)" en FriendlyName
        import re
        m = re.search(r"\b(COM\d+)\b", p["name"], re.IGNORECASE)
        key = m.group(1).upper() if m else p["name"].upper()
        ports_by_com[key] = p
    ports = list(ports_by_com.values())

    has_bt_radio = bool(win32_radios) or bool(reg["bt_adapters"]) or any(
        d["category"] == "Adaptador" or "bluetooth" in d["name"].lower()
        for d in bluetooth
    )
    bt_radio_active = bool(win32_radios) or any(
        d["category"] == "Adaptador" and d.get("status") == "OK"
        for d in bluetooth
    )

    return {
        "bluetooth_adapter": has_bt_radio,
        "bluetooth_radio_active": bt_radio_active,
        "bluetooth_devices": bluetooth,
        "serial_ports": ports,
        "tobii_usb_devices": reg["tobii_usb"],
        "helper_processes": procs,
        "profiles": HARDWARE_PROFILES,
        "error": pnp_err if (not bluetooth and pnp_err) else None,
    }


def check_tobii_g3_network(host: str = "192.168.75.51", timeout: float = 0.8) -> dict:
    """Comprueba si una unidad Tobii Pro Glasses 3 responde en red (IP por defecto 192.168.75.51)."""
    host = str(host or "192.168.75.51").strip()
    url = f"http://{host}/rest/system"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            if resp.status == 200:
                info = json.loads(resp.read().decode("utf-8", errors="replace"))
                return {"connected": True, "host": host, "info": info}
    except Exception:
        pass
    return {"connected": False, "host": host, "info": None}


def check_labrecorder_rcs(host: str = "127.0.0.1", port: int = 22345, timeout: float = 0.25) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False
