"""Suite formal de pruebas unitarias e integración para BELAP / NeuroLab Desktop.

Ejecutar con:
    python -m unittest discover -s tests -v
o:
    pytest
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import re
import sys
import tempfile
from threading import Event, Thread
import time
import unittest
import urllib.request

import numpy as np
import openpyxl
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.adapters.tobii_screen import cargar_tobii_screen_tsv
from backend.biometrics import calcular_sennsmetrics_bloque
from backend.edf_io import read_edf_as_xdf
from backend.eeg_analysis import ejecutar_pipeline_eeg
from backend.hal import (
    BITBRAIN_DEVICE_CATALOG,
    DeviceConfigStore,
    check_pc_readiness,
    get_full_catalog,
    sort_channels_anatomic,
    validate_device_signals,
)
from backend.hardware import (
    BITBRAIN_12_CH,
    BITBRAIN_32_CH,
    BITBRAIN_RING_CH,
    HARDWARE_PROFILES,
    scan_windows_hardware,
)
from backend.liblsl_native import NativeLSL
from backend.lsl_recorder import _detrend_ac
from backend.repository import ResearchRepository
from backend.ring_analysis import analizar_acelerometro, analizar_bvp, analizar_eda
from backend.senns_export import export_senns_format
from backend.server import iniciar_servidor
from backend.sync_audit import auditar_sincronizacion_xdf
from backend.xdf_io import XDFWriter, build_stream_header_xml

IS_WIN64 = sys.platform == "win32" and (ROOT / "libs" / "lsl.dll").is_file()


def _http_req(url: str, method: str = "GET", data=None, headers=None):
    hdrs = dict(headers or {})
    if isinstance(data, (dict, list)):
        body = json.dumps(data).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    elif isinstance(data, str):
        body = data.encode("utf-8")
    else:
        body = data
    req = urllib.request.Request(url, data=body, method=method, headers=hdrs)
    with urllib.request.urlopen(req, timeout=25) as resp:
        return resp.status, resp.read()


class TestBelapUnit(unittest.TestCase):
    """Nivel 1: Pruebas unitarias independientes de red y hardware."""

    def test_official_hardware_profiles(self):
        expected_diadem = {"Fp1", "Fp2", "AF7", "AF8", "F3", "F4", "P3", "P4", "PO7", "PO8", "O1", "O2"}
        self.assertEqual(set(BITBRAIN_12_CH), expected_diadem)
        self.assertEqual(len(BITBRAIN_12_CH), 12)
        self.assertEqual(len(BITBRAIN_32_CH), 32)
        self.assertEqual(len(BITBRAIN_RING_CH), 5)
        for k in ("bitbrain_12", "bitbrain_32", "bitbrain_ring", "tobii_spark", "tobii_fusion", "tobii_spectrum", "tobii_g3"):
            self.assertIn(k, HARDWARE_PROFILES)

    def test_biometrics_no_fabricated_fallbacks(self):
        sm_empty = calcular_sennsmetrics_bloque(
            pd.DataFrame(), pd.DataFrame(), {}, {"t_ini": 0.0, "t_fin": 5.0}, xdf_data=None
        )
        r = sm_empty["resumen"]
        for key in ("arousal", "valence", "engagement", "workload", "memorization", "impact"):
            self.assertIsNone(r[key])
        self.assertTrue(r["es_exploratorio"])
        self.assertIn("exploratorio", r["aviso_cientifico"].lower())

    def test_ring_dsp_32hz(self):
        fs = 32.0
        t = np.arange(0.0, 30.0, 1.0 / fs)
        eda = 4.0 + 0.01 * t + 0.6 * np.exp(-0.5 * ((t - 8.5) / 0.8) ** 2) + 0.5 * np.exp(-0.5 * ((t - 20.5) / 0.9) ** 2)
        bvp = np.sin(2 * math.pi * 1.2 * t)
        acc = np.column_stack([np.zeros_like(t), np.zeros_like(t), np.ones_like(t)])
        acc[(t >= 14.0) & (t <= 15.0), 2] = 1.8

        acc_r = analizar_acelerometro(t, acc, fs, motion_thresh_g=0.25)
        self.assertTrue(acc_r["available"])
        self.assertGreater(acc_r["motion_pct"], 2.0)

        eda_r = analizar_eda(t, eda, fs, scr_thresh_uS=0.05, motion_mask=acc_r["motion_mask"])
        self.assertGreaterEqual(eda_r["summary"]["scr_peaks_valid"], 2)

        bvp_r = analizar_bvp(t, bvp, fs, motion_mask=acc_r["motion_mask"])
        self.assertIsNotNone(bvp_r["summary"]["hr_mean_bpm"])
        self.assertLess(abs(bvp_r["summary"]["hr_mean_bpm"] - 72.0), 3.0)
        self.assertIn("32 Hz", bvp_r["summary"]["hrv_warning"])

    def test_sync_audit_detects_dropped_samples(self):
        with tempfile.TemporaryDirectory() as td:
            xp = Path(td) / "gap_test.xdf"
            w = XDFWriter(xp)
            w.write_stream_header(1, build_stream_header_xml("TestEEG", "EEG", 2, 100.0, "float32", "s1", "host", ["F3", "F4"]))
            ts1 = [10.0 + i * 0.01 for i in range(100)] + [11.5 + i * 0.01 for i in range(100)]
            w.write_samples(1, "float32", [[1.0, 2.0]] * len(ts1), ts1)
            w.write_clock_offset(1, 10.5, 0.001)
            w.write_clock_offset(1, 12.0, 0.0012)
            w.write_stream_footer(1, ts1[0], ts1[-1], len(ts1), [(10.5, 0.001), (12.0, 0.0012)])
            w.close()

            aud = auditar_sincronizacion_xdf(xp)
            self.assertEqual(aud["streams"][0]["gap_count"], 1)
            self.assertGreaterEqual(aud["streams"][0]["dropped_samples_est"], 40)
            self.assertEqual(aud["overall_status"], "bad")

    def test_tobii_pro_spark_tsv_importer(self):
        with tempfile.TemporaryDirectory() as td:
            tsv = Path(td) / "spark_60hz.tsv"
            rows = [
                "Recording timestamp\tRecording resolution width\tRecording resolution height\t"
                "Gaze point X\tGaze point Y\tPupil diameter left\tPupil diameter right\tEvent\tParticipant name"
            ]
            for i in range(120):
                ev = "STIM_1" if i == 30 else ""
                rows.append(f"{i * 16667}\t1920\t1080\t{640 + (i % 5)}\t{520 + (i % 4)}\t3.45\t3.50\t{ev}\tP_SPARK")
            tsv.write_text("\n".join(rows), encoding="utf-8")

            g, _, ev_df, meta = cargar_tobii_screen_tsv(tsv)
            self.assertEqual(len(g), 120)
            self.assertLess(abs(meta["hz_meta"] - 60.0), 2.0)
            self.assertEqual(meta["participante"], "P_SPARK")
            self.assertEqual(len(ev_df), 1)
            self.assertTrue(0.30 <= float(g["x"].median()) <= 0.38)

    def test_sqlite_repository_and_csv_export(self):
        with tempfile.TemporaryDirectory() as td:
            repo = ResearchRepository(td)
            st = repo.create_study("BELAP-NM", "Neuromarketing Empaques", "Diadem + Ring + Spark")
            repo.create_participant("P010", study_id=st["id"], age=23, sex="F", handedness="Diestro")
            repo.create_session(
                "P010", study_id=st["id"], task_name="Packaging",
                devices=["Bitbrain Diadem", "Bitbrain Ring"], xdf_file="sub-P010.xdf", sync_status="ok",
            )
            csv_out = repo.export_sessions_csv()
            self.assertIn("BELAP-NM", csv_out)
            self.assertIn("P010", csv_out)
            self.assertIn("Bitbrain Ring", csv_out)

    def test_frontend_dom_id_integrity(self):
        html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
        html_ids = set(re.findall(r'\bid="([^"]+)"', html))
        js_dir = ROOT / "frontend" / "js"
        dynamic_ids = {"plCloseBtn", "plEegNowBtn", "plAnalyzeNowBtn"}
        missing = []
        for js_file in sorted(js_dir.glob("*.js")):
            src = js_file.read_text(encoding="utf-8")
            for m in re.finditer(r"\$\(\s*'([^']+)'\s*\)", src):
                ident = m.group(1)
                if ident in dynamic_ids or ident.startswith(("bst-", "view-", "eeg-pane-", "sub-")):
                    continue
                if ident not in html_ids:
                    missing.append((js_file.name, ident))
        self.assertEqual(missing, [], f"IDs faltantes en index.html: {missing}")

    def test_hardware_scan_contract_and_ac_detrend(self):
        hw = scan_windows_hardware(include_pnp_fallback=False)
        for key in (
            "bluetooth_adapter",
            "bluetooth_radio_active",
            "bluetooth_devices",
            "serial_ports",
            "tobii_usb_devices",
            "helper_processes",
            "profiles",
            "error",
        ):
            self.assertIn(key, hw)
        self.assertIsInstance(hw["bluetooth_adapter"], bool)
        self.assertIsInstance(hw["bluetooth_radio_active"], bool)
        self.assertIn("sennslite_running", hw["helper_processes"])
        self.assertIn("tobii_manager_running", hw["helper_processes"])

        t = np.linspace(0.0, 2.0, 64)
        ac = 20.0 * np.sin(2.0 * math.pi * 10.0 * t)
        raw = 50000.0 + 180.0 * t + ac
        det = _detrend_ac(raw)
        self.assertLess(abs(float(np.mean(det))), 1e-6)
        self.assertLess(abs(float(np.std(det)) - float(np.std(ac))), 1.5)

    def test_edf_plus_reader_and_eeg_pipeline(self):
        with tempfile.TemporaryDirectory() as td:
            edf_path = Path(td) / "diadem_sample.edf"
            sigs = [f"EEG {c}-REF" for c in BITBRAIN_12_CH] + ["EDF Annotations"]
            ns = len(sigs)
            n_recs = 6
            fs = 256
            ann_samps = 32
            hdr_bytes = 256 + ns * 256

            def pad(s: str, n: int) -> bytes:
                return s.encode("latin1")[:n].ljust(n, b" ")

            main_hdr = (
                pad("0", 8) + pad("P_EDF", 80) + pad("BELAP_REC", 80)
                + pad("07.12.26", 8) + pad("10.00.00", 8) + pad(str(hdr_bytes), 8)
                + pad("EDF+C", 44) + pad(str(n_recs), 8) + pad("1", 8) + pad(str(ns), 4)
            )
            labels_b = b"".join(pad(s, 16) for s in sigs)
            trans_b = b"".join(pad("Dry", 80) for _ in range(ns))
            dims_b = b"".join(pad("uV" if i < 12 else "", 8) for i in range(ns))
            pmin_b = b"".join(pad("-500" if i < 12 else "-1", 8) for i in range(ns))
            pmax_b = b"".join(pad("500" if i < 12 else "1", 8) for i in range(ns))
            dmin_b = b"".join(pad("-32768", 8) for _ in range(ns))
            dmax_b = b"".join(pad("32767", 8) for _ in range(ns))
            pref_b = b"".join(pad("DC-40Hz", 80) for _ in range(ns))
            nsamp_b = b"".join(pad(str(fs if i < 12 else ann_samps), 8) for i in range(ns))
            res_b = b"".join(pad("", 32) for _ in range(ns))

            chunks = [main_hdr, labels_b, trans_b, dims_b, pmin_b, pmax_b, dmin_b, dmax_b, pref_b, nsamp_b, res_b]
            for r in range(n_recs):
                t_vec = r + np.arange(fs) / float(fs)
                for ch in range(12):
                    uv = 18.0 * np.sin(2.0 * math.pi * 10.0 * t_vec + ch * 0.15)
                    dig = np.clip(np.round((uv + 500.0) / 1000.0 * 65535.0 - 32768.0), -32768, 32767).astype("<i2")
                    chunks.append(dig.tobytes())
                tal = f"+{r}\x14\x14\x00".encode("utf-8")
                if r in (1, 3):
                    tal += f"+{r}.25\x14STIM_EDF\x14\x00".encode("utf-8")
                tal = tal.ljust(ann_samps * 2, b"\x00")[: ann_samps * 2]
                chunks.append(tal)

            edf_path.write_bytes(b"".join(chunks))
            res = ejecutar_pipeline_eeg(edf_path, l_freq=1.0, h_freq=30.0, notch_hz=60.0, resample_hz=128.0, erp_patterns=["STIM_EDF"])
            self.assertEqual(res["meta"]["channels"], list(BITBRAIN_12_CH))
            self.assertEqual(res["meta"]["faa"]["pair"], "F4-F3")
            self.assertGreaterEqual(res["meta"]["n_events"], 2)
            self.assertIn("STIM_EDF", res["meta"]["unique_events"])
            self.assertTrue(any(c["condicion"] == "STIM_EDF" for c in res["erp"]["conditions"]))

    def test_installer_assets_and_data_dir_resolution(self):
        from NeuroLab import resolve_data_dir

        self.assertTrue((ROOT / "assets" / "neurolab.ico").is_file())
        self.assertTrue((ROOT / "frontend" / "favicon.svg").is_file())
        self.assertTrue((ROOT / "installer" / "neurolab.iss").is_file())
        self.assertTrue((ROOT / "installer" / ".installed").is_file())

        with tempfile.TemporaryDirectory(prefix="belap_dir_") as td:
            root_p = Path(td) / "app"
            root_p.mkdir()
            prev_env = os.environ.pop("NEUROLAB_DATA_DIR", None)
            try:
                self.assertEqual(resolve_data_dir(root_p), (root_p / "datos_neurolab").resolve())

                (root_p / ".installed").write_text("installed\n", encoding="utf-8")
                fake_home = Path(td) / "home"
                inst_dir = resolve_data_dir(root_p, user_home=fake_home)
                self.assertEqual(inst_dir, (fake_home / "Documents" / "BELAP_NeuroLab").resolve())

                custom = Path(td) / "custom_data"
                os.environ["NEUROLAB_DATA_DIR"] = str(custom)
                self.assertEqual(resolve_data_dir(root_p), custom.resolve())
            finally:
                if prev_env is not None:
                    os.environ["NEUROLAB_DATA_DIR"] = prev_env
                else:
                    os.environ.pop("NEUROLAB_DATA_DIR", None)

    def test_sennslite_hal_catalog_and_rules(self):
        self.assertEqual(len(BITBRAIN_DEVICE_CATALOG), 15)
        full = get_full_catalog()
        self.assertIn("bth_diadem_ec", full)
        self.assertIn("bth_ring", full)
        self.assertIn("versatile_plus_32", full)
        self.assertIn("tobii_pro_spark", full)

        with self.assertRaises(ValueError):
            validate_device_signals("bth_diadem_ec", ["eeg", "photodiode", "din"])
        with self.assertRaises(ValueError):
            validate_device_signals("versatile_plus_32", ["eeg", "photodiode", "dio"])

        chs = ["O1", "Fp1", "Pz", "F3"]
        ordered = [chs[i] for i in sort_channels_anatomic(chs)]
        self.assertEqual(ordered, ["Fp1", "F3", "Pz", "O1"])

        with tempfile.TemporaryDirectory() as td:
            store = DeviceConfigStore(Path(td))
            with self.assertRaises(ValueError):
                store.update_settings({"markers": [{"key": "Space", "label": "A"}, {"key": "Space", "label": "B"}]})
            cfg = store.update_settings({"power_line_freq": 50, "csv_export_mode": "lite"})
            self.assertEqual(cfg["power_line_freq"], 50)
            self.assertEqual(cfg["csv_export_mode"], "lite")
            dev = store.save_device({"device_type": "bth_diadem_ec", "name": "diadem_lab", "serial": "BBT-E12-001"})
            self.assertEqual(dev["name"], "diadem_lab")

        pc = check_pc_readiness()
        self.assertIn("ok", pc)
        self.assertIn("warnings", pc)

    def test_sennslite_exporters_edf_csv_full_lite_roundtrip(self):
        with tempfile.TemporaryDirectory(prefix="belap_exp_") as td:
            tdp = Path(td)
            xp = tdp / "senns_rec.xdf"
            fs = 256.0
            w = XDFWriter(xp)
            w.write_stream_header(
                1,
                build_stream_header_xml("diadem_eeg", "EEG", 12, fs, "float32", "s_eeg", "host", list(BITBRAIN_12_CH)),
            )
            w.write_stream_header(
                2,
                build_stream_header_xml("Markers", "Markers", 1, 0.0, "string", "s_mk", "host", ["Marker"]),
            )
            # 2 s + hueco de 0.5 s + 2 s
            ts_a = [100.0 + i / fs for i in range(int(2 * fs))]
            ts_b = [102.5 + i / fs for i in range(int(2 * fs))]
            ts_all = ts_a + ts_b
            rows = [[18.0 * math.sin(2 * math.pi * 10.0 * (t - 100.0) + c * 0.2) for c in range(12)] for t in ts_all]
            w.write_samples(1, "float32", rows, ts_all)
            w.write_samples(2, "string", [["STIM_A"], ["STIM_A"]], [100.8, 103.0])
            w.write_stream_footer(1, ts_all[0], ts_all[-1], len(ts_all), [])
            w.write_stream_footer(2, 100.8, 103.0, 2, [])
            w.close()

            out_edf = export_senns_format(xp, tdp / "out", fmt="edf")
            self.assertTrue((Path(out_edf["output_dir"]) / "info.json").is_file())
            edf_f = Path(out_edf["output_dir"]) / "diadem_eeg.edf"
            self.assertTrue(edf_f.is_file())
            parsed = read_edf_as_xdf(edf_f)
            self.assertEqual(parsed["streams"][0]["info"]["channel_count"], 13)  # 12 EEG + mask_eeg
            res_eeg = ejecutar_pipeline_eeg(edf_f, l_freq=1.0, h_freq=30.0, notch_hz=60.0, resample_hz=128.0)
            self.assertEqual(res_eeg["meta"]["n_channels"], 12)

            out_full = export_senns_format(xp, tdp / "out", fmt="csv_full")
            df_full = pd.read_csv(Path(out_full["output_dir"]) / "diadem_eeg.csv")
            self.assertIn("ch1-AF7", df_full.columns)
            self.assertGreater(int(df_full["ch1-AF7"].isna().sum()), 50)

            out_lite = export_senns_format(xp, tdp / "out", fmt="csv_lite")
            df_lite = pd.read_csv(Path(out_lite["output_dir"]) / "diadem_eeg.csv")
            self.assertIn("sequenceNumber", df_lite.columns)
            self.assertIn("timestampReception", df_lite.columns)
            self.assertIn("timestamp", df_lite.columns)


class TestBelapIntegration(unittest.TestCase):
    """Nivel 2: Integración HTTP, pipeline Tobii Spark y loopback LSL 1.18 en Windows."""

    def test_server_boot_and_tobii_spark_flow(self):
        with tempfile.TemporaryDirectory(prefix="belap_srv_") as td:
            srv, base_url = iniciar_servidor(destino=td, puerto=0, abrir=False, usar_token=True)
            try:
                code, _ = _http_req(base_url)
                self.assertEqual(code, 200)
                code_ico, _ = _http_req(base_url + "favicon.svg")
                self.assertEqual(code_ico, 200)
                _, raw_ping = _http_req(base_url + "api/client/ping", "POST", "")
                self.assertTrue(json.loads(raw_ping)["ok"])
                self.assertTrue(srv.client_seen)
                self.assertFalse(srv.client_closed)
                _, raw_bye = _http_req(base_url + "api/client/bye", "POST", "")
                self.assertTrue(json.loads(raw_bye)["ok"])
                self.assertTrue(srv.client_closed)
                _, sid_b = _http_req(base_url + "sesion", "POST", "")
                sid = sid_b.decode("utf-8").strip()
                tsv_lines = [
                    "Recording timestamp\tRecording resolution width\tRecording resolution height\t"
                    "Gaze point X\tGaze point Y\tPupil diameter left\tPupil diameter right\tEvent"
                ]
                for i in range(180):
                    tsv_lines.append(f"{i * 16667}\t1920\t1080\t{500 if i < 90 else 1300}\t500\t3.5\t3.4\t{'STIM_A' if i == 10 else ''}")
                _http_req(base_url + f"{sid}/gazedata", "PUT", "\n".join(tsv_lines).encode("utf-8"))
                _, raw_prev = _http_req(base_url + f"{sid}/preview", "POST", "")
                prev = json.loads(raw_prev)
                self.assertLess(abs(prev["meta"]["hz"] - 60.0), 2.0)

                _, raw_an = _http_req(base_url + f"{sid}/analizar", "POST", {
                    "ancho": 1920, "alto": 1080, "params": [350, 100, 75, 0], "modo_ivt": "pixeles",
                    "bloques": [{
                        "nombre": "Spark Test", "frame_inicio": 0, "frame_fin": 179, "fps": 60,
                        "t_ini": 0.0, "t_fin": 2.95, "recortar_aoi": True, "apartados": [
                            {"nombre": "AOI_Izq", "tipo": "rect", "x1": 350, "y1": 350, "x2": 650, "y2": 650},
                            {"nombre": "AOI_Der", "tipo": "rect", "x1": 1150, "y1": 350, "x2": 1450, "y2": 650},
                        ],
                    }],
                })
                an = json.loads(raw_an)
                code_d, _ = _http_req(base_url + an["data_url"])
                code_p, _ = _http_req(base_url + an["pdf"])
                self.assertEqual(code_d, 200)
                self.assertEqual(code_p, 200)
            finally:
                srv.recorder.shutdown()
                srv.shutdown()
                srv.server_close()
                srv.sesiones.cleanup()

    @unittest.skipUnless(IS_WIN64, "Loopback nativo requiere libs/lsl.dll en Windows 64-bit")
    def test_lsl_loopback_diadem_plus_ring(self):
        with tempfile.TemporaryDirectory(prefix="belap_lsl_") as td:
            srv, base_url = iniciar_servidor(destino=td, puerto=0, abrir=False, usar_token=True)
            try:
                _, raw = _http_req(base_url + "api/lsl/status")
                st0 = json.loads(raw)
                self.assertTrue(st0["liblsl_available"])
                self.assertEqual(st0["streams"], [])

                lsl = NativeLSL(ROOT / "libs" / "lsl.dll")
                out_d = lsl.create_outlet("Bitbrain_Diadem_12ch", "EEG", 12, 256.0, "float32", "bb_diadem_ci")
                out_r = lsl.create_outlet("Bitbrain_Ring_32Hz", "Biosignal", 5, 32.0, "float32", "bb_ring_ci")
                stop_ev = Event()

                def prod_d():
                    t, dt = 0.0, 1.0 / 256.0
                    while not stop_ev.is_set():
                        for _ in range(8):
                            row = [0.0] + [16.0 * math.sin(2 * math.pi * 10.0 * t + ch * 0.2) for ch in range(1, 12)]
                            out_d.push_floats(row)
                            t += dt
                        time.sleep(8.0 / 256.0)

                def prod_r():
                    t, dt = 0.0, 1.0 / 32.0
                    while not stop_ev.is_set():
                        ph = t % 5.5
                        eda = 3.5 + 0.5 * math.exp(-0.5 * ((ph - 2.0) / 0.45) ** 2)
                        bvp = math.sin(2 * math.pi * 1.25 * t)
                        az = 1.8 if (4.8 <= ph <= 5.05) else 1.0
                        out_r.push_floats([eda, bvp, 0.0, 0.0, az])
                        t += dt
                        time.sleep(dt)

                t1 = Thread(target=prod_d, daemon=True)
                t2 = Thread(target=prod_r, daemon=True)
                t1.start(); t2.start()
                time.sleep(0.4)
                try:
                    _, raw = _http_req(base_url + "api/lsl/refresh", "POST", {"timeout": 1.0})
                    st_map = {s["name"]: s for s in json.loads(raw)["streams"]}
                    uid_d = st_map["Bitbrain_Diadem_12ch"]["uid"]
                    uid_r = st_map["Bitbrain_Ring_32Hz"]["uid"]

                    _http_req(base_url + "api/lsl/monitor/start", "POST", {"uid": uid_d, "exclusive": False})
                    _http_req(base_url + "api/lsl/monitor/start", "POST", {"uid": uid_r, "exclusive": False})
                    time.sleep(0.6)
                    _, raw = _http_req(base_url + "api/lsl/live-waves")
                    self.assertEqual(len(json.loads(raw)["monitors"]), 2)

                    _http_req(base_url + "api/lsl/start", "POST", {
                        "stream_uids": [uid_d, uid_r],
                        "participant": "P007", "session": "S001", "task": "DiademRing", "run": "001",
                    })
                    time.sleep(0.6)
                    for _ in range(4):
                        _http_req(base_url + "api/lsl/marker", "POST", {"label": "STIM_BRAND"})
                        time.sleep(1.1)
                    time.sleep(0.8)
                    _, raw = _http_req(base_url + "api/lsl/stop", "POST", {})
                    stopped = json.loads(raw)
                    xdf_name = stopped["file_name"]
                    self.assertGreater(stopped["sync_audit"]["overlap_pct"], 80.0)
                    _http_req(base_url + "api/lsl/monitor/stop", "POST", {})
                finally:
                    stop_ev.set()
                    t1.join(timeout=2.0); t2.join(timeout=2.0)
                    out_d.close(); out_r.close()

                _, raw = _http_req(base_url + "api/eeg/analyze", "POST", {
                    "source": "recording", "file_name": xdf_name,
                    "l_freq": 0.1, "h_freq": 30.0, "notch_hz": 60.0, "resample_hz": 128.0,
                    "avg_ref": True, "erp_reject_uv": 150.0, "erp_patterns": ["STIM_BRAND"],
                })
                eeg = json.loads(raw)
                self.assertIn("AF7", eeg["meta"]["bad_channels"])
                self.assertEqual(eeg["meta"]["faa"]["pair"], "F4-F3")
                self.assertNotIn("Fp1", eeg["erp"]["roi_p300"])

                _, raw = _http_req(base_url + "api/ring/analyze", "POST", {
                    "source": "recording", "file_name": xdf_name, "scr_thresh_uS": 0.03, "motion_thresh_g": 0.25,
                })
                ring = json.loads(raw)
                self.assertTrue(ring["meta"]["has_eda"] and ring["meta"]["has_bvp"] and ring["meta"]["has_acc"])
                self.assertIsNotNone(ring["bvp"]["summary"]["hr_mean_bpm"])

                code_x, xl_b = _http_req(base_url + eeg["excel_url"])
                self.assertEqual(code_x, 200)
                p_xl = Path(td) / "eeg_ci.xlsx"
                p_xl.write_bytes(xl_b)
                self.assertIn("PSD_Por_Condicion", openpyxl.load_workbook(p_xl).sheetnames)
            finally:
                srv.recorder.shutdown()
                srv.shutdown()
                srv.server_close()
                srv.sesiones.cleanup()

    @unittest.skipUnless(IS_WIN64, "Loopback nativo requiere libs/lsl.dll en Windows 64-bit")
    def test_diadem_dc_drift_live_monitor(self):
        with tempfile.TemporaryDirectory(prefix="belap_dc_") as td:
            srv, base_url = iniciar_servidor(destino=td, puerto=0, abrir=False, usar_token=True)
            try:
                lsl = NativeLSL(ROOT / "libs" / "lsl.dll")
                out = lsl.create_outlet("Bitbrain_Diadem_DC", "EEG", 12, 256.0, "float32", "bb_diadem_dc")
                stop_ev = Event()

                def prod():
                    t, dt = 0.0, 1.0 / 256.0
                    while not stop_ev.is_set():
                        for _ in range(8):
                            ac_val = 20.0 * math.sin(2.0 * math.pi * 10.0 * t)
                            row = [0.0] + [50000.0 + 80.0 * t + ac_val for _ in range(1, 12)]
                            out.push_floats(row)
                            t += dt
                        time.sleep(8.0 / 256.0)

                th = Thread(target=prod, daemon=True)
                th.start()
                time.sleep(0.45)
                try:
                    _, raw = _http_req(base_url + "api/lsl/refresh", "POST", {"timeout": 1.0})
                    streams = {s["name"]: s for s in json.loads(raw)["streams"]}
                    uid = streams["Bitbrain_Diadem_DC"]["uid"]
                    _http_req(base_url + "api/lsl/monitor/start", "POST", {"uid": uid, "exclusive": True})
                    time.sleep(0.85)
                    _, raw = _http_req(base_url + "api/lsl/live-waves")
                    mon = json.loads(raw)
                    q = mon["quality"]
                    self.assertEqual(q[0]["status"], "bad")
                    self.assertEqual(q[1]["status"], "ok")
                    self.assertGreaterEqual(q[1]["rms_uv"], 8.0)
                    self.assertLessEqual(q[1]["rms_uv"], 25.0)
                    self.assertLess(abs(float(np.mean(mon["waves"][1]["values"]))), 2.0)
                    _http_req(base_url + "api/lsl/monitor/stop", "POST", {})
                finally:
                    stop_ev.set()
                    th.join(timeout=2.0)
                    out.close()
            finally:
                srv.recorder.shutdown()
                srv.shutdown()
                srv.server_close()
                srv.sesiones.cleanup()

    @unittest.skipUnless(IS_WIN64, "Loopback nativo requiere libs/lsl.dll en Windows 64-bit")
    def test_hal_simulator_lsl_and_visual_filters_integration(self):
        with tempfile.TemporaryDirectory(prefix="belap_sim_") as td:
            srv, base_url = iniciar_servidor(destino=td, puerto=0, abrir=False, usar_token=True)
            try:
                _, raw_cat = _http_req(base_url + "api/hal/catalog")
                cat = json.loads(raw_cat)
                self.assertEqual(len(cat["bitbrain"]), 15)

                _, raw_sim = _http_req(base_url + "api/hal/sim/start", "POST", {"device_type": "bth_diadem_ec", "name": "diadem_sim"})
                sim_dev = json.loads(raw_sim)["device"]
                time.sleep(0.45)

                _, raw_ref = _http_req(base_url + "api/lsl/refresh", "POST", {"timeout": 1.0})
                streams = {s["name"]: s for s in json.loads(raw_ref)["streams"]}
                self.assertIn("SIM_diadem_sim_eeg", streams)
                uid = streams["SIM_diadem_sim_eeg"]["uid"]

                _http_req(base_url + "api/lsl/monitor/start", "POST", {"uid": uid, "exclusive": True})
                time.sleep(0.85)
                _, raw_w1 = _http_req(base_url + "api/lsl/live-waves")
                w1 = json.loads(raw_w1)
                # Debe excluir sequenceNumber (13 -> 12 canales EEG)
                self.assertEqual(w1["channel_count"], 12)
                self.assertEqual(w1["quality"][0]["status"], "ok")

                # Degradar canal 0 a SATURATED (nivel 4) y activar orden anatómico + filtros visuales
                _http_req(base_url + "api/hal/sim/quality", "POST", {
                    "device_id": sim_dev["device_id"], "channel_index": 0, "level": 4,
                })
                _http_req(base_url + "api/lsl/visual-filters", "POST", {
                    "enabled": True, "notch_enabled": True, "notch_hz": 60,
                    "pass_enabled": True, "pass_mode": "bandpass", "low_hz": 1.0, "high_hz": 30.0,
                    "channel_order": "anatomic",
                })
                time.sleep(0.95)
                _, raw_w2 = _http_req(base_url + "api/lsl/live-waves")
                w2 = json.loads(raw_w2)
                self.assertEqual(w2["channels"][0], "Fp1")
                q_by_lbl = {q["label"]: q for q in w2["quality"]}
                self.assertEqual(q_by_lbl["AF7"]["status"], "saturated")
                self.assertEqual(q_by_lbl["AF7"]["level"], 4)

                _http_req(base_url + "api/lsl/monitor/stop", "POST", {})
                _http_req(base_url + "api/hal/sim/stop", "POST", {})
            finally:
                srv.recorder.shutdown()
                srv.shutdown()
                srv.server_close()
                srv.sesiones.cleanup()


if __name__ == "__main__":
    unittest.main()
