# Arquitectura Técnica — Plataforma Multimodal BELAP

## 1. Principios de diseño
1. **Cero datos simulados en adquisición:** si no existen emisores LSL ni hardware conectado, la plataforma reporta estado `Desconectado` con 0 muestras.
2. **Desacoplamiento por adaptadores (`backend/adapters/`):** contrato único `DeviceAdapter` (`discover`, `get_status`) con implementaciones independientes por fabricante (`BitbrainLSLAdapter`, `TobiiProScreenAdapter`).
3. **Separación por capas:**
   - **Adquisición:** `liblsl_native.py` (`ctypes` sobre `lsl.dll`), `lsl_recorder.py` (inlets multipanel hasta 3 streams + escritura XDF 1.0), `hardware.py`.
   - **Sincronización y auditoría:** `xdf_io.py` (regresión lineal `ClockOffset`), `xdf_fusion.py`, `sync_audit.py` (detección de huecos, jitter P95, solapamiento).
   - **Procesamiento científico:** `eeg_analysis.py`, `ring_analysis.py`, `analysis.py`, `biometrics.py` (distinción explícita entre variables objetivas e índices exploratorios).
   - **Persistencia y reportes:** `repository.py` (SQLite `belap_research.db` + exportación CSV *tidy*), `experiments.py`, `batch_runner.py`, `exporter.py`, `rendering.py`.

## 2. Decisiones sobre Docker vs. Ejecución nativa
- **Adquisición en laboratorio:** ejecución **nativa en Windows**, evitando contenedores Docker para conservar acceso directo a Bluetooth (`Bitbrain SennsLite`), USB (`Tobii Pro Spark`), multicast UDP LSL y ventana gráfica VSync.
- **Análisis en nube / CI:** las pruebas unitarias e importadores offline son 100% portables y se validan en Linux y Windows mediante GitHub Actions (`.github/workflows/ci.yml`).
