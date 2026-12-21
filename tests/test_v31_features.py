"""Suite automatizada de verificación para BELAP NeuroLab Desktop v3.1 (Fases 1 a 4)."""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import time
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from urllib.request import Request, urlopen
from backend.adapters.tobii_lsl_bridge import TOBII_SPARK_CHANNELS, TOBII_SPARK_STREAM_NAME, pack_tobii_gaze_sample
from backend.adapters.tobii_screen import TobiiSparkBridgeManager
from backend.analysis import analizar, recortar_escena_aoi
from backend.experiments import (
    ExperimentManager,
    construir_cola_ejecucion,
    generar_orden_contrabalanceado,
    normalizar_sub_eventos,
    parse_timestamp_to_seconds,
)
from backend.geometry import (
    es_aoi_dinamica,
    interpolar_aoi_en_frame,
    normalizar_aoi,
    puntos_en_aoi_temporal,
    trasladar_aoi_a_vista,
)
from backend.lsl_recorder import RealLSLRecorder
from backend.multimodal_timeline import (
    calcular_evolucion_temporal_multimodal,
    exportar_timeline_csv,
    exportar_timeline_excel,
)
from backend.server import iniciar_servidor
from backend.sync_audit import auditar_sincronizacion_xdf
from backend.xdf_fusion import extraer_datos_tobii_desde_xdf
from backend.xdf_io import XDFWriter, build_stream_header_xml, read_xdf


class TestPhase1TobiiBridge(unittest.TestCase):
    def test_pack_tobii_gaze_sample_9_channels(self):
        sample = pack_tobii_gaze_sample({
            "left_gaze_point_on_display_area": (0.42, 0.51),
            "right_gaze_point_on_display_area": (0.44, 0.50),
            "left_pupil_diameter": 3.55,
            "right_pupil_diameter": 3.61,
            "left_gaze_point_validity": 1,
            "right_gaze_point_validity": 0,
            "device_time_stamp": 123456789,
        })
        self.assertEqual(len(sample), 9)
        self.assertEqual(len(TOBII_SPARK_CHANNELS), 9)
        self.assertAlmostEqual(sample[0], 0.42, places=4)
        self.assertAlmostEqual(sample[4], 3.55, places=4)
        self.assertEqual(sample[6], 1.0)
        self.assertEqual(sample[7], 0.0)
        # Ojo derecho inválido -> coordenadas deben emitirse como NaN (convención 0-1 estricta)
        self.assertTrue(np.isnan(sample[2]))
        self.assertTrue(np.isnan(sample[3]))
        self.assertAlmostEqual(sample[8], 123.456789, places=5)

    def test_tobii_xdf_binocular_normalized_0_1_and_atexit_cleanup(self):
        # 1) Validar convención (0-1) binocular y mapeo exacto de pupila en extraer_datos_tobii_desde_xdf
        with tempfile.TemporaryDirectory(prefix="belap_p1_norm_") as td:
            xdf_path = Path(td) / "tobii_spark.xdf"
            w = XDFWriter(xdf_path)
            w.write_stream_header(
                1,
                build_stream_header_xml(
                    TOBII_SPARK_STREAM_NAME, "Gaze", 9, 60.0, "double64",
                    channel_labels=list(TOBII_SPARK_CHANNELS),
                ),
            )
            samples = [
                [0.40, 0.50, 0.44, 0.52, 3.50, 3.60, 1.0, 1.0, 0.00],  # Ambos ojos válidos -> (0.42, 0.51)
                [0.30, 0.60, 0.99, 0.99, 3.40, 3.55, 1.0, 0.0, 0.02],  # Solo izq válido -> (0.30, 0.60)
                [0.20, 0.20, 0.20, 0.20, 3.30, 3.30, 0.0, 0.0, 0.04],  # Ningún ojo válido -> NaN
            ]
            w.write_samples(1, "double64", samples, [10.0, 10.02, 10.04])
            w.write_stream_footer(1, 10.0, 10.04, 3)
            w.close()

            g, _, _ = extraer_datos_tobii_desde_xdf(read_xdf(xdf_path))
            self.assertAlmostEqual(float(g["x"].iloc[0]), 0.42, places=4)
            self.assertAlmostEqual(float(g["y"].iloc[0]), 0.51, places=4)
            self.assertAlmostEqual(float(g["Izq_mm"].iloc[0]), 3.50, places=4)
            self.assertAlmostEqual(float(g["Der_mm"].iloc[0]), 3.60, places=4)
            self.assertAlmostEqual(float(g["x"].iloc[1]), 0.30, places=4)
            self.assertTrue(np.isnan(float(g["x"].iloc[2])))

            # 2) Validar que el hook atexit detiene limpiamente cualquier bridge activo sin dejar huérfanos
            mgr = TobiiSparkBridgeManager(ROOT, lsl_engine=None, config_dir=td)
            self.assertTrue(TobiiSparkBridgeManager._atexit_registered)
            st = mgr.start(frequency_hz=60.0, simulate=True)
            self.assertTrue(st["running"])
            TobiiSparkBridgeManager._cleanup_all_at_exit()
            self.assertFalse(mgr.get_status()["running"])

    def test_tobii_bridge_missing_sdk_reports_clear_diagnostic_without_crash(self):
        with tempfile.TemporaryDirectory(prefix="belap_p1_nosdk_") as td:
            mgr = TobiiSparkBridgeManager(ROOT, lsl_engine=None, config_dir=td)
            st = mgr.start(python_path="", frequency_hz=60.0, simulate=False)
            self.assertFalse(st["running"])
            self.assertEqual(st["state"], "error")
            self.assertTrue(len(st.get("error") or "") > 10)

    def test_tobii_bridge_lsl_record_and_sync_audit(self):
        with tempfile.TemporaryDirectory(prefix="belap_p1_lsl_") as td:
            rec = RealLSLRecorder(Path(td) / "xdf", dll_path=ROOT / "libs" / "lsl.dll")
            if not rec.lsl.available:
                self.skipTest("liblsl no disponible en este entorno")
            mgr = TobiiSparkBridgeManager(ROOT, lsl_engine=rec.lsl, config_dir=td)
            try:
                st = mgr.start(frequency_hz=60.0, simulate=True)
                self.assertTrue(st["running"], f"Bridge no arrancó: {st}")
                time.sleep(0.35)
                streams = rec.discover_streams(timeout=1.0)
                tobii_st = next((s for s in streams if s["name"] == TOBII_SPARK_STREAM_NAME), None)
                self.assertIsNotNone(tobii_st, f"No se descubrió {TOBII_SPARK_STREAM_NAME} en {streams}")
                self.assertEqual(tobii_st["modality"], "eyetracking")
                self.assertEqual(tobii_st["channel_count"], 9)

                rec.start_recording(
                    [tobii_st["uid"]],
                    participant="P001", session="S001", task="TobiiBridgeTest", run="001",
                )
                time.sleep(1.3)
                rec.inject_marker("STIM_START|COM_A")
                time.sleep(0.4)
                stop_info = rec.stop_recording()

                xdf_path = Path(stop_info["path"])
                self.assertTrue(xdf_path.is_file())
                xdf = read_xdf(xdf_path)
                gaze_streams = [s for s in xdf["streams"] if s["info"]["name"] == TOBII_SPARK_STREAM_NAME]
                self.assertEqual(len(gaze_streams), 1)
                self.assertEqual(gaze_streams[0]["info"]["channel_count"], 9)
                self.assertGreaterEqual(gaze_streams[0]["sample_count"], 60)

                aud = auditar_sincronizacion_xdf(xdf_path)
                tobii_aud = next((s for s in aud["streams"] if s["name"] == TOBII_SPARK_STREAM_NAME), None)
                self.assertIsNotNone(tobii_aud)
                self.assertAlmostEqual(tobii_aud["nominal_srate_hz"], 60.0, places=1)
                self.assertGreater(tobii_aud["effective_srate_hz"], 45.0)
            finally:
                mgr.stop()


class TestPhase2AudiovisualExperiments(unittest.TestCase):
    def test_williams_latin_square_counterbalancing(self):
        rows_4 = [generar_orden_contrabalanceado(4, f"P00{i}") for i in range(1, 5)]
        for r in rows_4:
            self.assertEqual(sorted(r), [0, 1, 2, 3])
        # Cada estímulo aparece exactamente una vez en cada posición serial
        for pos in range(4):
            self.assertEqual(sorted(r[pos] for r in rows_4), [0, 1, 2, 3])
        # Con n impar (3), 6 participantes cubren 2n filas balanceadas
        rows_3 = [generar_orden_contrabalanceado(3, f"P00{i}") for i in range(1, 7)]
        self.assertEqual(len({tuple(r) for r in rows_3}), 6)

    def test_sub_events_parsing_and_washout_interleaving(self):
        self.assertAlmostEqual(parse_timestamp_to_seconds("00:12.400"), 12.4, places=3)
        self.assertAlmostEqual(parse_timestamp_to_seconds("01:02.500"), 62.5, places=3)
        subs = normalizar_sub_eventos("00:18.200 -> LOGO_OUT\n00:12.400 -> BRAND_ONSET\n00:25.000, CTA")
        self.assertEqual([s["marker"] for s in subs], ["BRAND_ONSET", "LOGO_OUT", "CTA"])
        self.assertAlmostEqual(subs[0]["t_s"], 12.4, places=3)

        exp = {
            "id": "estudio_marcas",
            "nombre": "Comerciales",
            "orden_estimulos": "contrabalanceado",
            "washout_enabled": True,
            "washout_duracion_s": 7,
            "bloques": [
                {"id": "b0", "tipo": "instrucciones", "nombre": "Intro"},
                {"id": "v1", "tipo": "video", "nombre": "Com A", "video_id": "COM_A", "sub_eventos": subs},
                {"id": "v2", "tipo": "video", "nombre": "Com B", "video_id": "COM_B", "sub_eventos": []},
                {"id": "v3", "tipo": "video", "nombre": "Com C", "video_id": "COM_C", "sub_eventos": []},
                {"id": "b4", "tipo": "cuestionario", "nombre": "SAM"},
            ],
        }
        q1 = construir_cola_ejecucion(exp, participant_id="P001")
        q2 = construir_cola_ejecucion(exp, participant_id="P002")
        # Intro + v1 + washout + v2 + washout + v3 + SAM = 7 bloques
        self.assertEqual(len(q1), 7)
        self.assertEqual([b["tipo"] for b in q1], ["instrucciones", "video", "washout", "video", "washout", "video", "cuestionario"])
        self.assertEqual(q1[2]["duracion_s"], 7.0)
        # P001 y P002 reciben distinto orden de comerciales
        vids_p1 = [b["video_id"] for b in q1 if b["tipo"] == "video"]
        vids_p2 = [b["video_id"] for b in q2 if b["tipo"] == "video"]
        self.assertNotEqual(vids_p1, vids_p2)

        with tempfile.TemporaryDirectory(prefix="belap_p2_exp_") as td:
            mgr = ExperimentManager(td)
            saved = mgr.save_experiment(exp)
            reloaded = mgr.get_experiment(saved["id"])
            self.assertEqual(reloaded["orden_estimulos"], "contrabalanceado")
            self.assertTrue(reloaded["washout_enabled"])
            self.assertEqual(reloaded["bloques"][1]["sub_eventos"][0]["marker"], "BRAND_ONSET")

    def test_http_206_range_streaming_for_mp4(self):
        with tempfile.TemporaryDirectory(prefix="belap_p2_srv_") as td:
            srv, url = iniciar_servidor(destino=td, puerto=0, abrir=False, usar_token=False)
            try:
                payload = bytes(range(256)) * 8  # 2048 bytes simulando MP4
                req_put = Request(
                    f"{url}api/experiments/media",
                    data=payload,
                    headers={"X-File-Name": "spot_demo.mp4", "Content-Length": str(len(payload))},
                    method="PUT",
                )
                with urlopen(req_put, timeout=5) as r_put:
                    import json
                    meta = json.loads(r_put.read().decode("utf-8"))
                media_url = f"{url}{meta['url']}"

                req_rng = Request(media_url, headers={"Range": "bytes=100-199"})
                with urlopen(req_rng, timeout=5) as r_rng:
                    self.assertEqual(r_rng.status, 206)
                    self.assertEqual(r_rng.headers.get("Accept-Ranges"), "bytes")
                    self.assertEqual(r_rng.headers.get("Content-Range"), f"bytes 100-199/{len(payload)}")
                    self.assertEqual(r_rng.headers.get("Content-Type"), "video/mp4")
                    body = r_rng.read()
                    self.assertEqual(body, payload[100:200])
            finally:
                srv.shutdown()
                srv.server_close()


class TestPhase3DynamicAOIs(unittest.TestCase):
    def test_dynamic_aoi_linear_interpolation_rect_and_poly(self):
        aoi_rect = {
            "nombre": "Logo_Movil",
            "tipo": "rect",
            "start_frame": 10,
            "end_frame": 50,
            "keyframes": [
                {"frame": 10, "x1": 100, "y1": 200, "x2": 200, "y2": 300},
                {"frame": 50, "x1": 500, "y1": 200, "x2": 600, "y2": 300},
            ],
        }
        self.assertTrue(es_aoi_dinamica(aoi_rect))
        self.assertIsNone(interpolar_aoi_en_frame(aoi_rect, 9))
        self.assertIsNone(interpolar_aoi_en_frame(aoi_rect, 51))
        mid = interpolar_aoi_en_frame(aoi_rect, 30)
        self.assertAlmostEqual(mid["x1"], 300.0, places=3)
        self.assertAlmostEqual(mid["x2"], 400.0, places=3)

        # Polígono dinámico
        aoi_poly = {
            "nombre": "Producto_Poly",
            "tipo": "poly",
            "start_frame": 0,
            "end_frame": 20,
            "keyframes": [
                {"frame": 0, "puntos": [[0, 0], [100, 0], [100, 100], [0, 100]]},
                {"frame": 20, "puntos": [[200, 100], [300, 100], [300, 200], [200, 200]]},
            ],
        }
        mid_p = interpolar_aoi_en_frame(aoi_poly, 10)
        self.assertAlmostEqual(mid_p["puntos"][0][0], 100.0, places=3)
        self.assertAlmostEqual(mid_p["puntos"][0][1], 50.0, places=3)
        norm_p = normalizar_aoi(aoi_poly)
        self.assertTrue(norm_p.get("vertex_order_locked"))
        self.assertEqual(norm_p.get("vertex_count"), 4)

        # Bloqueo estricto de cantidad de vértices entre keyframes en polígonos dinámicos
        bad_poly = {
            "nombre": "Poly_Inconsistente",
            "tipo": "poly",
            "keyframes": [
                {"frame": 0, "puntos": [[0, 0], [100, 0], [100, 100], [0, 100]]},
                {"frame": 20, "puntos": [[200, 100], [300, 100], [250, 200]]},
            ],
        }
        with self.assertRaises(ValueError):
            normalizar_aoi(bad_poly)

        # Traslado a vista local preserva keyframes trasladados
        vis = trasladar_aoi_a_vista(aoi_rect, cx1=50, cy1=100, vis_w=600, vis_h=300, block_f_ini=0, block_fps=25.0)
        self.assertEqual(len(vis["keyframes"]), 2)
        self.assertAlmostEqual(vis["keyframes"][0]["x1"], 50.0, places=2)
        self.assertAlmostEqual(vis["keyframes"][1]["x1"], 450.0, places=2)

    def test_dynamic_aoi_temporal_metrics_and_static_compat(self):
        import pandas as pd

        # 4 segundos a 50 Hz (200 muestras), fps=25 -> frames 0..100
        # Logo se mueve linealmente de x=[200..300] en frame 25 (t=1.0s) a x=[600..700] en frame 75 (t=3.0s)
        t = np.linspace(0.0, 3.98, 200)
        frames = t * 25.0
        px = np.where((frames >= 25) & (frames <= 75), 250.0 + (frames - 25.0) * 8.0, 50.0)
        py = np.full_like(px, 250.0)
        g_df = pd.DataFrame({
            "t": t,
            "x": px / 1919.0,
            "y": py / 1079.0,
            "X_mm": np.zeros_like(t),
            "Y_mm": np.zeros_like(t),
            "Z_mm": np.full_like(t, 650.0),
            "Izq_mm": np.full_like(t, 3.5),
            "Der_mm": np.full_like(t, 3.5),
            "valido_2d": np.ones(len(t), dtype=bool),
        })
        imu_df = pd.DataFrame(columns=["t", "Giro_deg_s", "Acel_m_s2"])
        ev_df = pd.DataFrame(columns=["t", "Evento", "Categoria"])

        aoi_dyn = {
            "nombre": "Logo_Dinamico",
            "tipo": "rect",
            "start_frame": 25,
            "end_frame": 75,
            "keyframes": [
                {"frame": 25, "x1": 200, "y1": 200, "x2": 300, "y2": 300},
                {"frame": 75, "x1": 600, "y1": 200, "x2": 700, "y2": 300},
            ],
        }
        aoi_static = {
            "nombre": "Fondo_Estatico",
            "tipo": "rect",
            "x1": 0, "y1": 200, "x2": 100, "y2": 300,
        }
        self.assertFalse(es_aoi_dinamica(normalizar_aoi(aoi_static)))

        bloque = {
            "nombre": "Comercial_1",
            "frame_inicio": 0,
            "frame_fin": 99,
            "fps": 25.0,
            "t_ini": 0.0,
            "t_fin": 4.0,
            "recortar_aoi": False,
            "apartados": [aoi_dyn, aoi_static],
            "frame_base": None,
        }
        _, _, tablas = analizar(
            (g_df, imu_df, ev_df), bloque, ancho=1920, alto=1080,
            velocidad=1000.0, minimo_ms=100.0, salto_ms=75.0,
            modo_ivt="pixeles",
        )
        areas = tablas["Áreas"].set_index("Área")
        # Logo dinámico debe captar ~2.0 s entre t=1.0s y t=3.0s, con TTFF ~ 1.0 s
        self.assertAlmostEqual(float(areas.loc["Logo_Dinamico", "TTFF_mirada_s"]), 1.0, delta=0.06)
        self.assertAlmostEqual(float(areas.loc["Logo_Dinamico", "Mirada_s"]), 2.0, delta=0.12)
        # AOI estática retrocompatible debe captar el resto (~2.0 s) con 2 visitas (1 revisita)
        self.assertAlmostEqual(float(areas.loc["Fondo_Estatico", "Mirada_s"]), 2.0, delta=0.12)
        self.assertEqual(int(areas.loc["Fondo_Estatico", "Visitas"]), 2)
        self.assertEqual(int(areas.loc["Fondo_Estatico", "Revisitas"]), 1)

        vista = recortar_escena_aoi(bloque, tablas, 1920, 1080)
        self.assertEqual(len(vista["apartados_vis"][0]["keyframes"]), 2)
        self.assertEqual(vista["apartados_vis"][0]["block_fps"], 25.0)


class TestPhase4MultimodalTimeline(unittest.TestCase):
    def test_sliding_window_faa_engagement_theta_ring_and_exports(self):
        import pandas as pd

        with tempfile.TemporaryDirectory(prefix="belap_p4_tl_") as td:
            xdf_path = Path(td) / "sub-P001_ses-S001_task-Marcas_run-001.xdf"
            diadem_ch = ["AF7", "Fp1", "Fp2", "AF8", "F3", "F4", "P3", "P4", "PO7", "O1", "O2", "PO8"]
            sf_eeg = 256.0
            dur = 24.0
            t0 = 1000.0
            n_eeg = int(sf_eeg * dur)
            t_eeg = np.arange(n_eeg) / sf_eeg

            # Comercial COM_MARCA_X: [4.0s .. 20.0s], BRAND_ONSET en 10.0s (t_rel = 6.0s)
            rng = np.random.default_rng(42)
            eeg = rng.normal(0.0, 2.0, size=(n_eeg, len(diadem_ch)))
            # Inyectar alpha 10 Hz mas fuerte en hemisferio derecho (F4, Fp2, AF8) -> FAA > 0
            right_idx = [diadem_ch.index(c) for c in ("F4", "Fp2", "AF8")]
            left_idx = [diadem_ch.index(c) for c in ("F3", "Fp1", "AF7")]
            for i in right_idx:
                eeg[:, i] += 26.0 * np.sin(2 * np.pi * 10.0 * t_eeg)
            for i in left_idx:
                eeg[:, i] += 9.0 * np.sin(2 * np.pi * 10.0 * t_eeg)

            # En la segunda mitad del comercial (t >= 12.0s, es decir t_rel >= 8.0s),
            # aumentar Beta 20 Hz en fronto-parietales (Engagement) y Theta 6 Hz en frontales
            second_half = (t_eeg >= 12.0) & (t_eeg <= 20.0)
            fp_idx = [diadem_ch.index(c) for c in ("F3", "F4", "P3", "P4", "PO7", "PO8")]
            for i in fp_idx:
                eeg[second_half, i] += 22.0 * np.sin(2 * np.pi * 20.0 * t_eeg[second_half])
            frontal_idx = [diadem_ch.index(c) for c in ("AF7", "Fp1", "Fp2", "AF8", "F3", "F4")]
            for i in frontal_idx:
                eeg[second_half, i] += 18.0 * np.sin(2 * np.pi * 6.0 * t_eeg[second_half])

            # Bitbrain Ring 32 Hz con pico SCR fásico (+0.45 uS) en t=12.5s (t_rel=8.5s -> +2.5s tras BRAND_ONSET)
            sf_ring = 32.0
            n_ring = int(sf_ring * dur)
            t_ring = np.arange(n_ring) / sf_ring
            eda = 4.2 + 0.45 * np.exp(-0.5 * ((t_ring - 12.5) / 0.8) ** 2)
            bvp = 0.5 * np.sin(2 * np.pi * 1.2 * t_ring)
            ring_mat = np.column_stack([eda, bvp, np.zeros(n_ring), np.zeros(n_ring), np.ones(n_ring)])

            w = XDFWriter(xdf_path)
            w.write_stream_header(1, build_stream_header_xml(
                "Bitbrain_Diadem_EEG", "EEG", len(diadem_ch), sf_eeg, "float32", channel_labels=diadem_ch,
            ))
            w.write_stream_header(2, build_stream_header_xml(
                "Bitbrain_Ring", "GSR", 5, sf_ring, "float32",
                channel_labels=["EDA_uS", "BVP", "ACC_X", "ACC_Y", "ACC_Z"],
            ))
            w.write_stream_header(3, build_stream_header_xml(
                "NeuroLab_Markers", "Markers", 1, 0.0, "string", channel_labels=["Marker"],
            ))
            w.write_samples(1, "float32", eeg.astype(np.float32).tolist(), (t0 + t_eeg).tolist())
            w.write_samples(2, "float32", ring_mat.astype(np.float32).tolist(), (t0 + t_ring).tolist())
            w.write_samples(
                3, "string",
                [
                    ["BASELINE_START"],
                    ["BASELINE_END"],
                    ["STIM_START|COM_MARCA_X"],
                    ["SUB_EVENT|COM_MARCA_X|BRAND_ONSET"],
                    ["STIM_END|COM_MARCA_X"],
                ],
                [t0 + 0.0, t0 + 4.0, t0 + 4.0, t0 + 10.0, t0 + 20.0],
            )
            w.write_stream_footer(1, t0, t0 + t_eeg[-1], n_eeg)
            w.write_stream_footer(2, t0, t0 + t_ring[-1], n_ring)
            w.write_stream_footer(3, t0 + 0.0, t0 + 20.0, 5)
            w.close()

            tl = calcular_evolucion_temporal_multimodal(
                xdf_path, window_s=2.0, step_s=0.5, notch_hz=60.0, resample_hz=128.0, avg_ref=False,
            )
            self.assertEqual(tl["meta"]["n_commercials"], 1)
            self.assertTrue(tl["meta"]["has_ring_eda"])
            self.assertAlmostEqual(tl["meta"]["spectral_resolution_hz"], 0.5, places=4)
            self.assertTrue(tl["meta"]["has_baseline"])
            self.assertAlmostEqual(tl["meta"]["baseline"]["duration_s"], 4.0, places=2)
            self.assertEqual(tl["meta"]["faa_pairs_available"], ["F4-F3", "Fp2-Fp1", "AF8-AF7"])

            comm = tl["commercials"][0]
            self.assertEqual(comm["commercial_id"], "COM_MARCA_X")
            self.assertAlmostEqual(comm["duration_s"], 16.0, places=2)
            self.assertEqual(len(comm["sub_events"]), 1)
            self.assertEqual(comm["sub_events"][0]["label"], "BRAND_ONSET")
            self.assertAlmostEqual(comm["sub_events"][0]["t_rel_s"], 6.0, places=2)

            rows = comm["rows"]
            self.assertGreaterEqual(len(rows), 25)
            # FAA positiva en todos los pares
            self.assertGreater(np.mean([r["faa_F4_F3"] for r in rows]), 0.6)
            self.assertGreater(np.mean([r["faa_Fp2_Fp1"] for r in rows]), 0.6)
            self.assertGreater(np.mean([r["faa_AF8_AF7"] for r in rows]), 0.6)

            # Segunda mitad (t_center >= 9.0) tiene mayor Engagement y mayor Theta frontal que primera mitad (t_center <= 6.0)
            first_half = [r for r in rows if r["t_center_s"] <= 6.0]
            second_half_rows = [r for r in rows if r["t_center_s"] >= 9.0]
            self.assertGreater(
                np.mean([r["engagement"] for r in second_half_rows]),
                np.mean([r["engagement"] for r in first_half]) * 1.5,
            )
            self.assertGreater(
                np.mean([r["frontal_theta_abs_uV2"] for r in second_half_rows]),
                np.mean([r["frontal_theta_abs_uV2"] for r in first_half]) * 1.5,
            )

            # Ring SCR pico dentro de la ventana fisiológica [+1 s, +5 s] post-BRAND_ONSET
            scr_in_win = [r["scr_phasic_uS"] for r in rows if r["in_scr_window_1_5s"]]
            scr_before = [r["scr_phasic_uS"] for r in rows if r["t_center_s"] <= 4.0]
            self.assertGreater(max(scr_in_win), max(scr_before) + 0.1)

            # Exportaciones CSV (R/SPSS/JASP) y Excel (.xlsx)
            csv_p = exportar_timeline_csv(tl, td)
            xl_p = exportar_timeline_excel(tl, td)
            self.assertTrue(csv_p.is_file())
            self.assertTrue(xl_p.is_file())

            df_csv = pd.read_csv(csv_p)
            self.assertEqual(len(df_csv), len(rows))
            for col in (
                "commercial_id", "t_center_s", "faa_F4_F3", "faa_Fp2_Fp1", "faa_AF8_AF7",
                "engagement_beta_alpha_theta", "frontal_theta_abs_uV2", "scr_phasic_uS", "in_scr_window_1_5s",
                "faa_F4_F3_norm_base", "faa_primary_norm_base", "engagement_norm_base_pct",
                "frontal_theta_abs_norm_base_pct", "frontal_theta_rel_norm_base_diff", "scr_phasic_norm_base_uS",
            ):
                self.assertIn(col, df_csv.columns)
            # La segunda mitad del comercial (con mayor Beta/Theta) debe mostrar cambio porcentual positivo sobre Baseline
            sh_csv = df_csv[df_csv["t_center_s"] >= 9.0]
            self.assertGreater(float(sh_csv["engagement_norm_base_pct"].mean()), 50.0)
            self.assertGreater(float(sh_csv["frontal_theta_abs_norm_base_pct"].mean()), 50.0)
            # Verificar también que Excel contiene las columnas normalizadas respecto a Baseline
            df_xl = pd.read_excel(xl_p, sheet_name="Serie_Temporal")
            self.assertIn("engagement_norm_base_pct", df_xl.columns)
            self.assertIn("faa_primary_norm_base", df_xl.columns)


class TestV32DesktopUiUxBackend(unittest.TestCase):
    def test_theme_persistence_and_serial_validation(self):
        from backend.hal.catalog import DeviceConfigStore

        with tempfile.TemporaryDirectory(prefix="belap_v32_cfg_") as td:
            store = DeviceConfigStore(Path(td))
            self.assertEqual(store.get_all()["theme"], "light")
            cfg = store.update_settings({"theme": "dark"})
            self.assertEqual(cfg["theme"], "dark")
            with self.assertRaises(ValueError):
                store.update_settings({"theme": "neon"})

            # Serial válido para Bitbrain Diadem y Tobii Pro Spark
            d1 = store.save_device({"device_type": "bth_diadem_ec", "name": "diadem_1", "serial": "BBT-E12-001"})
            self.assertEqual(d1["serial"], "BBT-E12-001")
            d2 = store.save_device({"device_type": "tobii_pro_spark", "name": "spark_1", "serial": "TPS-001", "frequency_hz": 60})
            self.assertEqual(d2["serial"], "TPS-001")
            self.assertEqual(d2["frequency_hz"], 60.0)
            d3 = store.save_device({"device_type": "tobii_pro_glasses3", "name": "g3_1", "serial": "TG03-001", "host": "192.168.75.51"})
            self.assertEqual(d3["host"], "192.168.75.51")

            # Seriales inválidos rechazados
            with self.assertRaises(ValueError):
                store.save_device({"device_type": "bth_diadem_ec", "name": "bad", "serial": ""})
            with self.assertRaises(ValueError):
                store.save_device({"device_type": "bth_diadem_ec", "name": "bad", "serial": "WRONG-999"})
            with self.assertRaises(ValueError):
                store.save_device({"device_type": "tobii_pro_spark", "name": "bad", "serial": "TPS- 001!"})

    def test_sqlite_participant_upsert_optional_demographics(self):
        from backend.repository import ResearchRepository

        with tempfile.TemporaryDirectory(prefix="belap_v32_sql_") as td:
            repo = ResearchRepository(td)
            p1 = repo.upsert_participant(code="P010", study_code="BELAP_BRAND_01", age=None, sex="", handedness="")
            self.assertEqual(p1["code"], "P010")
            self.assertIsNone(p1["age"])
            # Actualizar demográficos opcionales del mismo participante sin error UNIQUE
            p2 = repo.upsert_participant(code="P010", study_code="BELAP_BRAND_01", age=24, sex="F", handedness="Diestro")
            self.assertEqual(p2["id"], p1["id"])
            self.assertEqual(p2["age"], 24)
            self.assertEqual(p2["sex"], "F")
            self.assertEqual(p2["handedness"], "Diestro")


class TestV321StabilizationAndNeuroViews(unittest.TestCase):
    def test_duplicate_serial_rejected_in_catalog(self):
        from backend.hal.catalog import DeviceConfigStore

        with tempfile.TemporaryDirectory(prefix="belap_v321_cat_") as td:
            store = DeviceConfigStore(Path(td) / "devices.json")
            d1 = store.save_device({"device_type": "bth_diadem_ec", "name": "diadem_1", "serial": "BBT-E12-DUP01"})
            # Actualizar el mismo UUID con el mismo serial sí está permitido
            store.save_device({"uuid": d1["uuid"], "device_type": "bth_diadem_ec", "name": "diadem_1_edit", "serial": "BBT-E12-DUP01"})
            # Registrar otro dispositivo distinto con el mismo serial debe fallar
            with self.assertRaises(ValueError):
                store.save_device({"device_type": "bth_diadem_ec", "name": "diadem_2", "serial": "BBT-E12-DUP01"})

    def test_sync_audit_chunked_lsl_stream_zero_false_drops(self):
        with tempfile.TemporaryDirectory(prefix="belap_v321_chunk_") as td:
            xp = Path(td) / "chunked_clean.xdf"
            w = XDFWriter(xp)
            w.write_stream_header(
                1,
                build_stream_header_xml("SIM_bth_diadem_ec_eeg", "EEG", 2, 256.0, "float32", "s_eeg", "host", ["F3", "F4"]),
            )
            # Simular 100 chunks limpios de 8 muestras a 256 Hz (dt intra-chunk ~ 0.0001 s, salto entre chunks = 8/256 s)
            ts_chunks = []
            t_cur = 100.0
            for _ in range(100):
                for j in range(8):
                    ts_chunks.append(t_cur + j * 0.00005)
                t_cur += 8.0 / 256.0
            w.write_samples(1, "float32", [[1.0, -1.0]] * len(ts_chunks), ts_chunks)
            w.write_clock_offset(1, 100.5, 0.0002)
            w.write_stream_footer(1, ts_chunks[0], ts_chunks[-1], len(ts_chunks), [(100.5, 0.0002)])
            w.close()

            aud = auditar_sincronizacion_xdf(xp)
            st0 = aud["streams"][0]
            self.assertEqual(st0["gap_count"], 0)
            self.assertEqual(st0["dropped_samples_est"], 0)
            self.assertEqual(st0["status"], "ok")
            self.assertEqual(aud["overall_status"], "ok")

    def test_advanced_eeg_neuro_visualizations_payload(self):
        from backend.eeg_analysis import ejecutar_pipeline_eeg

        with tempfile.TemporaryDirectory(prefix="belap_v321_adv_") as td:
            xp = Path(td) / "sub-P009_ses-S001_task-Adv_run-001.xdf"
            chs = ["AF7", "Fp1", "Fp2", "AF8", "F3", "F4", "P3", "P4", "PO7", "O1", "O2", "PO8"]
            sf = 256.0
            n = int(sf * 8.0)
            t = np.arange(n) / sf
            rng = np.random.default_rng(7)
            data = rng.normal(0.0, 2.0, size=(n, len(chs)))
            # Inyectar Alpha 10 Hz en occipitales y Beta 18 Hz en frontales
            for c in ("O1", "O2", "PO7", "PO8"):
                data[:, chs.index(c)] += 18.0 * np.sin(2 * np.pi * 10.0 * t)
            for c in ("F3", "F4", "Fp1", "Fp2"):
                data[:, chs.index(c)] += 12.0 * np.sin(2 * np.pi * 18.0 * t)

            w = XDFWriter(xp)
            w.write_stream_header(1, build_stream_header_xml("Diadem_EEG", "EEG", len(chs), sf, "float32", "s1", "host", chs))
            w.write_samples(1, "float32", data.tolist(), (500.0 + t).tolist())
            w.write_stream_footer(1, 500.0, 500.0 + float(t[-1]), n, [])
            w.close()

            res = ejecutar_pipeline_eeg(xp, l_freq=0.5, h_freq=30.0, notch_hz=60.0, resample_hz=128.0)
            adv = res.get("advanced") or {}
            # 1. Espectrograma STFT
            spec = adv["spectrogram"]
            self.assertGreater(len(spec["times_s"]), 5)
            self.assertGreater(len(spec["freqs_hz"]), 10)
            self.assertIn("Global", spec["z_db"])
            self.assertEqual(len(spec["z_db"]["Global"]), len(spec["freqs_hz"]))
            # 2. Evolución de bandas
            evo = adv["band_evolution"]
            self.assertEqual(len(evo["series"]["Alpha"]), len(evo["times_s"]))
            # 3. Mapa topográfico 2D
            topo = adv["topomap"]
            self.assertEqual(len(topo["electrodes"]), 12)
            for m in ("Delta", "Theta", "Alpha", "Beta", "Engagement"):
                self.assertIn(m, topo["grids"])
                self.assertEqual(len(topo["grids"][m]), 35)
            # 4. Perfil por lóbulos
            lobes = {r["lobe"] for r in adv["lobe_profile"]}
            self.assertTrue({"Frontal", "Parietal", "Occipital"}.issubset(lobes))
            # 5. Conectividad funcional
            conn = adv["connectivity"]
            self.assertEqual(len(conn["global"]), 12)
            self.assertEqual(len(conn["alpha"]), 12)
            self.assertEqual(len(conn["theta"]), 12)
            self.assertAlmostEqual(conn["global"][0][0], 1.0, places=3)
            # 6. Mapa topográfico diferencial, carga cognitiva/relajación y estructura ERD/ERS
            self.assertIn("diff_topomap", adv)
            self.assertIn("Alpha", adv["diff_topomap"]["grids"])
            self.assertEqual(len(adv["band_evolution"]["cognitive_load"]), len(evo["times_s"]))
            self.assertEqual(len(adv["band_evolution"]["relaxation_ratio"]), len(evo["times_s"]))
            self.assertIn("erd_ers", adv)


class TestV33GroupGrandAverageAndFixationLocked(unittest.TestCase):
    def _write_multimodal_xdf(self, path: Path, seed: int, include_gaze: bool = False):
        chs = ["AF7", "Fp1", "Fp2", "AF8", "F3", "F4", "P3", "P4", "PO7", "O1", "O2", "PO8"]
        sf = 256.0
        dur = 18.0
        n = int(sf * dur)
        t = np.arange(n) / sf
        rng = np.random.default_rng(seed)
        eeg = rng.normal(0.0, 2.0, size=(n, len(chs)))
        # COM_A [2..8 s]: fuerte Alpha en F4 (FAA alta) y Beta moderado
        m_a = (t >= 2.0) & (t <= 8.0)
        eeg[m_a, chs.index("F4")] += 22.0 * np.sin(2 * np.pi * 10.0 * t[m_a])
        eeg[m_a, chs.index("F3")] += 7.0 * np.sin(2 * np.pi * 10.0 * t[m_a])
        # COM_B [10..16 s]: mayor Beta fronto-parietal (Engagement más alto) y FAA menor
        m_b = (t >= 10.0) & (t <= 16.0)
        for c in ("F3", "F4", "P3", "P4"):
            eeg[m_b, chs.index(c)] += 20.0 * np.sin(2 * np.pi * 20.0 * t[m_b])
        eeg[m_b, chs.index("F3")] += 18.0 * np.sin(2 * np.pi * 10.0 * t[m_b])
        eeg[m_b, chs.index("F4")] += 8.0 * np.sin(2 * np.pi * 10.0 * t[m_b])

        # Ring 32 Hz (EDA + BVP + ACC)
        sf_r = 32.0
        n_r = int(sf_r * dur)
        tr = np.arange(n_r) / sf_r
        eda = 3.0 + 0.02 * np.sin(2 * np.pi * 0.04 * tr) + 0.35 * np.exp(-0.5 * ((tr - 5.0) / 0.8) ** 2) + 0.65 * np.exp(-0.5 * ((tr - 13.0) / 0.8) ** 2)
        bvp = np.sin(2 * np.pi * 1.15 * tr)
        ring = np.column_stack([eda, bvp, np.zeros(n_r), np.zeros(n_r), np.ones(n_r)])

        w = XDFWriter(path)
        w.write_stream_header(1, build_stream_header_xml("Bitbrain_Diadem", "EEG", len(chs), sf, "float32", f"eeg_{seed}", "host", chs))
        w.write_samples(1, "float32", eeg.tolist(), (1000.0 + t).tolist())
        w.write_stream_footer(1, 1000.0, 1000.0 + float(t[-1]), n, [])

        w.write_stream_header(2, build_stream_header_xml("Bitbrain_Ring", "Ring", 5, sf_r, "float32", f"ring_{seed}", "host", ["EDA_uS", "BVP", "ACC_X", "ACC_Y", "ACC_Z"]))
        w.write_samples(2, "float32", ring.tolist(), (1000.0 + tr).tolist())
        w.write_stream_footer(2, 1000.0, 1000.0 + float(tr[-1]), n_r, [])

        mk_t = [1000.2, 1002.0, 1004.0, 1008.0, 1010.0, 1012.0, 1016.0]
        mk_v = [["WASH_BASE"], ["STIM_START|COM_A"], ["BRAND_ONSET|COM_A"], ["STIM_END|COM_A"], ["STIM_START|COM_B"], ["BRAND_ONSET|COM_B"], ["STIM_END|COM_B"]]
        w.write_stream_header(3, build_stream_header_xml("NeuroLab_Markers", "Markers", 1, 0.0, "string", f"mk_{seed}", "host", ["Marker"]))
        w.write_samples(3, "string", mk_v, mk_t)
        w.write_stream_footer(3, mk_t[0], mk_t[-1], len(mk_t), [])

        if include_gaze:
            sf_g = 60.0
            n_g = int(sf_g * dur)
            tg = np.arange(n_g) / sf_g
            gx = np.where(tg < 9.0, 0.50, 0.15) + rng.normal(0.0, 0.004, size=n_g)
            gy = np.where(tg < 9.0, 0.50, 0.20) + rng.normal(0.0, 0.004, size=n_g)
            garr = np.column_stack([gx, gy, gx, gy, np.full(n_g, 3.4), np.full(n_g, 3.4), np.ones(n_g), np.ones(n_g), tg])
            w.write_stream_header(4, build_stream_header_xml("TobiiPro_Spark_Gaze", "Gaze", 9, sf_g, "float32", f"gz_{seed}", "host", ["gaze_x_left", "gaze_y_left", "gaze_x_right", "gaze_y_right", "pupil_left", "pupil_right", "validity_left", "validity_right", "device_ts"]))
            w.write_samples(4, "float32", garr.tolist(), (1000.0 + tg).tolist())
            w.write_stream_footer(4, 1000.0, 1000.0 + float(tg[-1]), n_g, [])

        w.close()

    def test_group_analysis_grand_average_stats_and_exports(self):
        from backend.group_analysis import analizar_grupo_xdf, exportar_grupo_r_spss

        with tempfile.TemporaryDirectory(prefix="belap_v33_grp_") as td:
            td_p = Path(td)
            files = []
            for idx, pid in enumerate(("P001", "P002", "P003"), start=1):
                fp = td_p / f"sub-{pid}_ses-S001_task-Marcas_run-001.xdf"
                self._write_multimodal_xdf(fp, seed=100 + idx)
                files.append(fp)

            res = analizar_grupo_xdf(files, window_s=2.0, step_s=0.5)
            self.assertEqual(res["meta"]["n_participants"], 3)
            self.assertEqual(set(res["meta"]["commercial_ids"]), {"COM_A", "COM_B"})
            self.assertEqual(res["grand_average"]["COM_A"]["n_participants"], 3)
            self.assertGreater(len(res["comparisons"]), 0)
            # Verificar prueba t-pareada exacta y p-valor válido
            faa_cmp = [c for c in res["comparisons"] if "FAA" in c["metrica"]][0]
            self.assertEqual(faa_cmp["test"], "t-pareada")
            self.assertIsNotNone(faa_cmp["p_value"])
            self.assertLess(faa_cmp["p_value"], 0.05)

            csv_p, xl_p = exportar_grupo_r_spss(res, td_p / "out")
            self.assertTrue(csv_p.is_file())
            self.assertTrue(xl_p.is_file())

    def test_fixation_locked_gaze_eeg_ring_and_ring_phasic_hr(self):
        from backend.fixation_locked import analizar_fusion_fixation_locked
        from backend.ring_analysis import ejecutar_pipeline_ring

        with tempfile.TemporaryDirectory(prefix="belap_v33_fl_") as td:
            fp = Path(td) / "sub-P010_ses-S001_task-Fusion_run-001.xdf"
            self._write_multimodal_xdf(fp, seed=55, include_gaze=True)

            fl = analizar_fusion_fixation_locked(fp)
            self.assertTrue(fl["available"])
            self.assertGreaterEqual(fl["n_fixations"], 2)
            aoi_names = {r["AOI"] for r in fl["by_aoi"]}
            self.assertIn("Centro (Foco / Logo)", aoi_names)

            ring_r = ejecutar_pipeline_ring(fp)
            self.assertIn("phasic_hr", ring_r["bvp"])
            self.assertGreater(ring_r["bvp"]["phasic_hr"]["n_events"], 0)
            self.assertGreater(len(ring_r["eda"]["density"]["bins_s"]), 0)

    def test_v34_psychopy_conditions_csv_jitter_2afc_and_trial_log(self):
        from backend.experiments import ExperimentManager, construir_cola_ejecucion, importar_condiciones_csv

        csv_txt = (
            "nombre,tipo,duracion_s,marker,marca,condicion,jitter_min_s,jitter_max_s,allowed_keys,correct_key,option_a,option_b\n"
            "Fijacion 1,baseline,2,FIX_1,,,1.5,2.5,,,,\n"
            "Marca A vs B,choice_2afc,0,CMP_AB,IncaKola,Emocional,,,A L,A,Inca Kola,Kola Real\n"
        )
        blocks = importar_condiciones_csv(csv_txt)
        self.assertEqual(len(blocks), 2)
        self.assertEqual(blocks[0]["jitter_min_s"], 1.5)
        self.assertEqual(blocks[0]["jitter_max_s"], 2.5)
        self.assertIn("marca=IncaKola", blocks[1]["marker"])
        self.assertEqual(blocks[1]["option_a"], "Inca Kola")

        exp = {
            "id": "psy_demo",
            "nombre": "Demo PsychoPy",
            "photodiode_enabled": True,
            "photodiode_corner": "bottom-right",
            "bloques": blocks,
        }
        q = construir_cola_ejecucion(exp, participant_id="P002", rng_seed=42)
        self.assertGreaterEqual(q[0]["duracion_s"], 1.5)
        self.assertLessEqual(q[0]["duracion_s"], 2.5)
        self.assertIn("sides_swapped", q[1])

        with tempfile.TemporaryDirectory(prefix="belap_v34_psy_") as td:
            mgr = ExperimentManager(td)
            saved = mgr.save_experiment(exp)
            self.assertTrue(saved["photodiode_enabled"])
            self.assertEqual(saved["photodiode_corner"], "bottom-right")

            run_res = mgr.save_run_log({
                "participant": "P002",
                "experiment_id": "psy_demo",
                "experiment_name": "Demo PsychoPy",
                "xdf_file": "sub-P002.xdf",
                "trials": [
                    {
                        "trial_idx": 1, "block_id": "csv_1", "block_type": "choice_2afc",
                        "nombre": "Marca A vs B", "marker": "CMP_AB", "jitter_s": 1.85,
                        "key_pressed": "A", "rt_ms": 642.5, "correct": True, "choice_selected": "Inca Kola",
                    }
                ],
                "surveys": [],
            })
            csv_path = mgr.runs_dir / run_res["trials_csv"]
            self.assertTrue(csv_path.is_file())
            txt = csv_path.read_text(encoding="utf-8-sig")
            self.assertIn("642.5", txt)
            self.assertIn("Inca Kola", txt)


if __name__ == "__main__":
    unittest.main()
