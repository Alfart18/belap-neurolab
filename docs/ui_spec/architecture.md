# Arquitectura Frontend Conectada al Backend Python/LSL — BELAP NeuroLab (FASE 2)

## 1. Principio de Desacoplamiento
Ningún archivo `.py` del backend (`backend/lsl_recorder.py`, `backend/adapters/bitbrain_lsl.py`, `backend/server.py`, `backend/hal/`, `backend/senns_export.py`, `backend/eeg_analysis.py`, `backend/ring_analysis.py`, `backend/repository.py`) se modifica. El nuevo frontend consume exclusivamente la API HTTP JSON existente en el puerto local dinámico.

## 2. Mapa de Comunicación Frontend → Backend

| Módulo Frontend | Endpoints Backend Consumidos | Frecuencia / Modo |
|---|---|---|
| `core.js` (Estado, Navegación, Heartbeat) | `POST api/client/ping`, `POST api/client/bye`, `GET api/historial`, `POST sesion` | Heartbeat cada 2.5 s + bajo demanda |
| `devices_view.js` (Vista 1: Dispositivos y Simulador) | `GET api/hal/catalog`, `POST api/hal/devices/save`, `POST api/hal/devices/delete`, `POST api/hal/pc-check`, `POST api/hal/bt-settings`, `GET api/hardware/scan`, `POST api/hardware/tobii-check`, `GET api/adapters/status`, `POST api/hal/sim/start`, `POST api/hal/sim/stop`, `POST api/hal/sim/quality` | Al entrar a Vista 1 y acciones de usuario |
| `sensors_view.js` (Vista 2: Verificación Sensores) | `POST api/lsl/refresh`, `GET api/lsl/status`, `POST api/lsl/monitor/start`, `POST api/lsl/monitor/stop`, `GET api/lsl/live-waves`, `POST api/lsl/visual-filters` | Polling `/api/lsl/live-waves` cada 220 ms solo mientras `currentView === 'checking'` |
| `recording_view.js` (Vista 3: Grabación y Marcadores) | `GET api/lsl/status`, `POST api/lsl/start`, `POST api/lsl/stop`, `POST api/lsl/marker`, `GET api/lsl/recordings`, `POST api/lsl/sync-audit`, `POST api/lsl/export-format`, `POST api/lsl/attach`, `POST api/lsl/analyze` | Polling `/api/lsl/status` cada 1 s |
| `settings_view.js` (Vista 4B: Configuración) | `GET api/hal/catalog`, `POST api/hal/config` | Bajo demanda |
| Módulos Científicos (Vista 4A: Análisis) | `eeg_module.js` (`/api/eeg/*`), `ring_module.js` (`/api/ring/*`), `studies_module.js` (`/api/research/*`), `experiments.js` (`/api/experiments/*`), `video_editor.js` / `studio_report.js` / `batch.js` (`/{sid}/*`, `/lote/*`) | Preservar 100 % de IDs y contratos |
