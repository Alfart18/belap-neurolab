"""Simulador realista no bloqueante para todos los perfiles Bitbrain (paridad bbtsimunit.dll).

IMPORTANTE:
- Está APAGADO por defecto; solo se activa explícitamente cuando el usuario enciende el Modo Simulador.
- Publica outlets LSL reales (cuando libs/lsl.dll está disponible) con el esquema oficial de SennsLite V2.0
  (<name>_eeg, <name>_signal, <name>_imu, {deviceID}_quality) + canal n+1 sequenceNumber, permitiendo
  probar pantallas, impedancias interactivas, filtros visuales, grabación XDF y exportación EDF+/CSV sin cascos físicos.
"""

from __future__ import annotations

import math
from pathlib import Path
from threading import Event, Lock, Thread
import time
from typing import Any

import numpy as np

from ..liblsl_native import NativeLSL
from .catalog import get_full_catalog
from .interfaces import DeviceProfile, IBiometricDevice, QualityLevel


class SimulatedBiometricDevice(IBiometricDevice):
    """Instancia de simulación en tiempo real para cualquier perfil de catálogo."""

    def __init__(
        self,
        dev_id: str,
        profile: DeviceProfile,
        name: str,
        signals: list[str] | None = None,
        layout: list[str] | None = None,
        power_line_hz: int = 60,
        lsl_engine: NativeLSL | None = None,
    ):
        self._id = dev_id
        self._profile = profile
        self._name = name or profile.display_name
        self._signals = signals or list(profile.default_signals)
        self._layout = layout or list(profile.default_layout)
        self._power_line_hz = float(power_line_hz)
        self._lsl = lsl_engine

        self._lock = Lock()
        self._stop_ev = Event()
        self._thread: Thread | None = None
        self._outlets: list[Any] = []
        self._connected = False
        self._streaming = False
        self._battery_pct = 92

        primary_spec = profile.signals[0]
        self._n_primary = len(self._layout) if self._layout else primary_spec.channels
        self._channel_quality: list[int] = [int(QualityLevel.OPTIMAL)] * self._n_primary

    @property
    def device_id(self) -> str:
        return self._id

    @property
    def profile(self) -> DeviceProfile:
        return self._profile

    def set_channel_quality(self, ch_index: int, level: int) -> None:
        lvl = max(0, min(4, int(level)))
        with self._lock:
            if 0 <= ch_index < len(self._channel_quality):
                self._channel_quality[ch_index] = lvl

    def connect(self) -> bool:
        self._connected = True
        return True

    def disconnect(self) -> None:
        self.stop_streaming()
        self._connected = False

    def start_streaming(self) -> None:
        if self._streaming:
            return
        self._stop_ev.clear()
        self._streaming = True
        self._connected = True

        # Crear outlets LSL oficiales siguiendo convención SennsLite V2.0
        primary_spec = self._profile.signals[0]
        stream_suffix = primary_spec.lsl_suffix
        stream_name = f"SIM_{self._name}{stream_suffix}"
        stream_type = "EEG" if self._profile.category == "eeg" else (
            "Biosignal" if self._profile.category == "biosignal" else "Gaze"
        )
        # Incluir canal extra n+1 = sequenceNumber para paridad con SennsLite V2.0 en EEG/Ring
        include_seq = self._profile.vendor == "Bitbrain"
        n_lsl_ch = self._n_primary + (1 if include_seq else 0)
        srate = float(primary_spec.srate_hz)
        block_n = max(1, int(primary_spec.samples_per_block))

        main_outlet = None
        qual_outlet = None
        if self._lsl is not None:
            try:
                labels = list(self._layout[: self._n_primary])
                if len(labels) < self._n_primary:
                    labels.extend(f"Ch{i + 1}" for i in range(len(labels), self._n_primary))
                if include_seq:
                    labels.append("sequenceNumber")
                main_outlet = self._lsl.create_outlet(
                    name=stream_name,
                    stype=stream_type,
                    channel_count=n_lsl_ch,
                    nominal_srate=srate,
                    channel_format="float32",
                    source_id=f"belap_sim_{self._id}_{primary_spec.signal_id}",
                )
                self._outlets.append(main_outlet)
            except Exception:
                main_outlet = None

            if self._profile.category in ("eeg", "biosignal") and self._profile.device_type != "bth_biosensing":
                try:
                    q_n = 3 if self._profile.device_type == "bth_ring" else self._n_primary
                    qual_outlet = self._lsl.create_outlet(
                        name=f"{self._name}_quality",
                        stype="Markers",
                        channel_count=q_n,
                        nominal_srate=1.0,
                        channel_format="float32",
                        source_id=f"belap_sim_{self._id}_quality",
                    )
                    self._outlets.append(qual_outlet)
                except Exception:
                    qual_outlet = None

        # Crear outlets auxiliares (IMU 9 ejes, ExG, Photodiode, DIN/DIO) igual que SennsLite V2.0
        aux_outlets: list[tuple[Any, Any, float, int]] = []  # (spec, outlet, srate, block_n)
        if self._lsl is not None:
            enabled_set = set(self._signals)
            for spec in self._profile.signals[1:]:
                if spec.signal_id not in enabled_set:
                    continue
                try:
                    aux_n = spec.channels + (1 if include_seq else 0)
                    aux_type = (
                        "IMU" if "imu" in spec.signal_id
                        else ("ExG" if spec.signal_id == "exg"
                              else ("Photodiode" if spec.signal_id == "photodiode"
                                    else ("Digital" if spec.signal_id in ("din", "dio", "dout") else "Aux")))
                    )
                    aux_out = self._lsl.create_outlet(
                        name=f"SIM_{self._name}{spec.lsl_suffix}",
                        stype=aux_type,
                        channel_count=aux_n,
                        nominal_srate=float(spec.srate_hz),
                        channel_format="float32",
                        source_id=f"belap_sim_{self._id}_{spec.signal_id}",
                    )
                    self._outlets.append(aux_out)
                    aux_outlets.append((spec, aux_out, float(spec.srate_hz), max(1, int(spec.samples_per_block))))
                except Exception:
                    pass

        # Estado fisiológico independiente por canal (ruido rosa 1/f + fases aleatorias + husos Alpha)
        self._eeg_rng_init = False
        self._pink_b0 = np.zeros(max(1, self._n_primary), dtype=np.float64)
        self._pink_b1 = np.zeros(max(1, self._n_primary), dtype=np.float64)
        self._pink_b2 = np.zeros(max(1, self._n_primary), dtype=np.float64)
        self._ch_phases = np.zeros((max(1, self._n_primary), 3), dtype=np.float64)
        self._ch_freqs = np.zeros((max(1, self._n_primary), 3), dtype=np.float64)

        def worker():
            t = 0.0
            dt = 1.0 / srate
            seq = 0
            rng = np.random.default_rng(abs(hash(self._id)) % (2**32))
            self._pink_b0.fill(0.0)
            self._pink_b1.fill(0.0)
            self._pink_b2.fill(0.0)
            # Frecuencias y fases independientes por canal (evita ondas clonadas)
            self._ch_phases = rng.uniform(0.0, 2.0 * math.pi, size=(max(1, self._n_primary), 3))
            self._ch_freqs = np.column_stack([
                rng.uniform(4.8, 7.2, size=max(1, self._n_primary)),    # Theta individual
                rng.uniform(9.2, 11.4, size=max(1, self._n_primary)),   # Alpha individual
                rng.uniform(15.5, 23.5, size=max(1, self._n_primary)),  # Beta individual
            ])
            last_q_push = 0.0
            aux_next_t = {spec.signal_id: 0.0 for spec, _, _, _ in aux_outlets}
            block_dur = block_n * dt
            next_wake = time.perf_counter()
            try:
                while not self._stop_ev.is_set():
                    with self._lock:
                        q_snap = list(self._channel_quality)

                    for _ in range(block_n):
                        row = self._synthesize_sample(t, q_snap, rng)
                        if include_seq:
                            row.append(float(seq))
                        if main_outlet is not None:
                            main_outlet.push_floats(row)

                        # Emitir señales auxiliares (IMU 32 Hz, Fotodiodo 256 Hz, ExG 256 Hz, etc.)
                        for spec, aux_out, aux_sr, _ in aux_outlets:
                            sid = spec.signal_id
                            if t + 1e-9 >= aux_next_t[sid]:
                                arow = self._synthesize_aux_sample(spec, t, rng)
                                if include_seq:
                                    arow.append(float(seq))
                                aux_out.push_floats(arow)
                                aux_next_t[sid] += 1.0 / aux_sr
                        t += dt

                    seq += 1
                    now = time.perf_counter()
                    if qual_outlet is not None and (now - last_q_push) >= 1.0:
                        q_vec = [float(v) for v in (q_snap[:3] if self._profile.device_type == "bth_ring" else q_snap)]
                        qual_outlet.push_floats(q_vec)
                        last_q_push = now

                    # Reloj monotónico compensado sin deriva (elimina micro-pausas del timer Windows)
                    next_wake += block_dur
                    rem = next_wake - time.perf_counter()
                    if rem > 0.002:
                        self._stop_ev.wait(timeout=rem)
                    elif rem < -0.25:
                        next_wake = time.perf_counter()
            finally:
                for out in self._outlets:
                    try:
                        out.close()
                    except Exception:
                        pass
                self._outlets.clear()

        self._thread = Thread(target=worker, daemon=True)
        self._thread.start()

    def _synthesize_sample(self, t: float, q_levels: list[int], rng: np.random.Generator) -> list[float]:
        if self._profile.device_type == "bth_ring":
            ph = t % 8.0
            eda = 4.2 + 0.02 * math.sin(2 * math.pi * 0.08 * t) + 0.55 * math.exp(-0.5 * ((ph - 2.5) / 0.6) ** 2)
            bvp = 28.0 * math.sin(2 * math.pi * 1.2 * t) + 8.0 * math.sin(2 * math.pi * 2.4 * t + 0.5)
            ax, ay, az = float(rng.normal(0.0, 0.02)), float(rng.normal(0.0, 0.02)), 1.0 + float(rng.normal(0.0, 0.02))
            if q_levels[0] == QualityLevel.SATURATED:
                eda = 99.9
            elif q_levels[0] == QualityLevel.BAD:
                eda += float(rng.normal(0.0, 1.2))
            if len(q_levels) > 2 and q_levels[2] == QualityLevel.BAD:
                az += 0.9 * math.sin(2 * math.pi * 3.5 * t)
            return [eda, bvp, ax, ay, az]

        if self._profile.category == "eye_tracking":
            gx = 0.5 + 0.25 * math.sin(2 * math.pi * 0.22 * t)
            gy = 0.5 + 0.18 * math.cos(2 * math.pi * 0.17 * t)
            pl = 3.4 + 0.2 * math.sin(2 * math.pi * 0.12 * t)
            pr = pl + float(rng.normal(0.0, 0.03))
            return [gx, gy, pl, pr, 1.0, 1.0][: self._n_primary]

        # EEG fisiológico realista: fondo 1/f independiente por canal + husos Alpha + parpadeos frontales reales
        blink_phase = t % 4.8
        blink = 52.0 * math.exp(-0.5 * ((blink_phase - 1.6) / 0.085) ** 2)
        hum = math.sin(2 * math.pi * self._power_line_hz * t)
        vals: list[float] = []
        for ci in range(self._n_primary):
            lbl = self._layout[ci] if ci < len(self._layout) else f"Ch{ci + 1}"
            q = q_levels[ci] if ci < len(q_levels) else QualityLevel.OPTIMAL
            if q == QualityLevel.NO_MEASUREMENT:
                vals.append(0.0)
                continue
            if q == QualityLevel.SATURATED:
                # Señal saturada/recortada en rieles ±3000 uV (nivel 4)
                vals.append(3000.0 if math.sin(2.0 * math.pi * 2.5 * t + ci) >= 0 else -3000.0)
                continue

            # Ruido rosa 1/f (filtro Paul Kellet de 3 polos independiente por canal)
            w = float(rng.normal(0.0, 1.0))
            self._pink_b0[ci] = 0.997 * self._pink_b0[ci] + w * 0.055
            self._pink_b1[ci] = 0.985 * self._pink_b1[ci] + w * 0.115
            self._pink_b2[ci] = 0.920 * self._pink_b2[ci] + w * 0.240
            pink_uv = (self._pink_b0[ci] + self._pink_b1[ci] + self._pink_b2[ci] + w * 0.16) * 8.5

            is_occ = lbl.startswith(("O", "PO", "P"))
            is_prefront = lbl.startswith(("Fp", "AF"))
            is_front = lbl.startswith("F") and not is_prefront

            f_th, f_al, f_be = self._ch_freqs[ci]
            p_th, p_al, p_be = self._ch_phases[ci]
            # Modulación lenta en husos (spindles) distinta por canal
            alpha_env = 0.55 + 0.45 * math.sin(2 * math.pi * (0.28 + 0.03 * (ci % 5)) * t + p_al)
            alpha = (11.5 if is_occ else 4.2) * alpha_env * math.sin(2 * math.pi * f_al * t + p_al)
            theta = 3.2 * math.sin(2 * math.pi * f_th * t + p_th)
            beta = (3.4 if (is_front or is_prefront) else 2.1) * math.sin(2 * math.pi * f_be * t + p_be)
            eog = blink * (1.0 if lbl.startswith("Fp") else (0.55 if lbl.startswith("AF") else (0.22 if is_front else 0.0)))

            sig = pink_uv + alpha + theta + beta + eog + float(rng.normal(0.0, 1.8))

            if q == QualityLevel.FAIR:
                sig += 28.0 * hum + float(rng.normal(0.0, 16.0))
            elif q == QualityLevel.BAD:
                sig += 115.0 * hum + float(rng.normal(0.0, 72.0))
            else:
                sig += 1.2 * hum

            # Offset DC suave típico de electrodos secos Bitbrain Diadem
            if self._profile.device_type in ("bth_diadem_ec", "bth_diadem_b", "bth_motor_cap"):
                sig += 12000.0 + 4.0 * t
            vals.append(float(sig))
        return vals

    def _synthesize_aux_sample(self, spec: Any, t: float, rng: np.random.Generator) -> list[float]:
        """Sintetiza señales auxiliares realistas (IMU movimiento cabeza, ExG, Fotodiodo, TTL)."""
        sid = spec.signal_id
        n = int(spec.channels)
        if "imu" in sid:
            # Simular postura estable + giro/cabeceo realista cada ~5.5 s para ver artefactos de movimiento
            mov_env = math.exp(-0.5 * (((t % 5.5) - 2.6) / 0.28) ** 2)
            ax = 0.04 * math.sin(2 * math.pi * 0.35 * t) + 0.35 * mov_env * math.sin(2 * math.pi * 1.8 * t) + float(rng.normal(0.0, 0.015))
            ay = 0.03 * math.cos(2 * math.pi * 0.25 * t) + 0.22 * mov_env * math.cos(2 * math.pi * 1.4 * t) + float(rng.normal(0.0, 0.015))
            az = 1.00 - 0.08 * mov_env + float(rng.normal(0.0, 0.015))
            gx = 2.0 * math.sin(2 * math.pi * 0.4 * t) + 55.0 * mov_env * math.sin(2 * math.pi * 2.1 * t) + float(rng.normal(0.0, 0.8))
            gy = 1.5 * math.cos(2 * math.pi * 0.3 * t) + 38.0 * mov_env * math.cos(2 * math.pi * 1.7 * t) + float(rng.normal(0.0, 0.8))
            gz = 1.2 * math.sin(2 * math.pi * 0.2 * t) + 28.0 * mov_env + float(rng.normal(0.0, 0.7))
            mx = 24.0 + 3.5 * mov_env + float(rng.normal(0.0, 0.3))
            my = -12.0 + 2.5 * mov_env + float(rng.normal(0.0, 0.3))
            mz = 41.0 - 2.0 * mov_env + float(rng.normal(0.0, 0.3))
            return [ax, ay, az, gx, gy, gz, mx, my, mz][:n]
        if sid == "photodiode":
            # Pulso óptico limpio cada 4 s (simula flash de sincronización de estímulo en pantalla)
            pulse = 350.0 if (t % 4.0) < 0.25 else 10.0
            return [pulse + float(rng.normal(0.0, 2.0))] * n
        if sid in ("din", "dio", "dout"):
            bit = 1.0 if (t % 4.0) < 0.20 else 0.0
            return [bit] * n
        if sid == "exg":
            # ECG / EMG bipolar realista
            ecg = 180.0 * math.exp(-0.5 * (((t % 0.85) - 0.2) / 0.022) ** 2)
            return [ecg + float(rng.normal(0.0, 6.0)) for _ in range(n)]
        return [float(rng.normal(0.0, 5.0)) for _ in range(n)]

    def stop_streaming(self) -> None:
        self._stop_ev.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        self._streaming = False

    def get_quality(self) -> list[dict[str, Any]]:
        with self._lock:
            return [
                {
                    "index": i,
                    "label": self._layout[i] if i < len(self._layout) else f"Ch{i + 1}",
                    "level": int(q),
                }
                for i, q in enumerate(self._channel_quality)
            ]

    def get_status(self) -> dict[str, Any]:
        return {
            "device_id": self._id,
            "device_type": self._profile.device_type,
            "display_name": self._profile.display_name,
            "name": self._name,
            "connected": self._connected,
            "streaming": self._streaming,
            "simulated": True,
            "battery_pct": self._battery_pct,
            "channels": list(self._layout[: self._n_primary]),
            "quality": self.get_quality(),
        }


class BitbrainSimulatorManager:
    """Administra dispositivos simulados activos de forma aislada y bajo demanda explícita."""

    def __init__(self, libs_dir: Path | None = None):
        self._lock = Lock()
        self._devices: dict[str, SimulatedBiometricDevice] = {}
        self._lsl: NativeLSL | None = None
        if libs_dir is not None:
            dll = Path(libs_dir) / "lsl.dll"
            if dll.is_file():
                try:
                    self._lsl = NativeLSL(dll)
                except Exception:
                    self._lsl = None

    def start_device(
        self,
        device_type: str,
        name: str = "",
        layout: list[str] | None = None,
        power_line_hz: int = 60,
    ) -> dict[str, Any]:
        cat = get_full_catalog()
        if device_type not in cat:
            raise ValueError(f"Tipo de dispositivo no válido para simulación: {device_type}")
        prof = cat[device_type]
        dev_id = f"sim_{device_type}"
        with self._lock:
            prev = self._devices.pop(dev_id, None)
        if prev is not None:
            prev.disconnect()

        sim = SimulatedBiometricDevice(
            dev_id=dev_id,
            profile=prof,
            name=name or prof.device_type,
            layout=layout,
            power_line_hz=power_line_hz,
            lsl_engine=self._lsl,
        )
        sim.connect()
        sim.start_streaming()
        with self._lock:
            self._devices[dev_id] = sim
        return sim.get_status()

    def set_quality(self, device_id: str, channel_index: int, level: int) -> dict[str, Any]:
        with self._lock:
            sim = self._devices.get(device_id)
        if sim is None:
            raise ValueError(f"Dispositivo simulado no encontrado: {device_id}")
        sim.set_channel_quality(channel_index, level)
        return sim.get_status()

    def stop_device(self, device_id: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            if device_id is None:
                items = list(self._devices.values())
                self._devices.clear()
            else:
                d = self._devices.pop(device_id, None)
                items = [d] if d is not None else []
        for sim in items:
            sim.disconnect()
        return self.list_status()

    def list_status(self) -> list[dict[str, Any]]:
        with self._lock:
            return [d.get_status() for d in self._devices.values()]
