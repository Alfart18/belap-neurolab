<div align="center">

# BELAP NeuroLab Desktop

**Open-source, offline-first multimodal neurophysiology & neuromarketing research platform**  
*Real-time LSL/XDF acquisition · EEG (`12 ch` / `32 ch`) · EDA/HRV/ACC · Eye Tracking (`Tobii Pro Spark` & `Glasses 3`)*

[![BELAP CI](https://github.com/Alfart18/belap-neurolab/actions/workflows/ci.yml/badge.svg)](https://github.com/Alfart18/belap-neurolab/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB.svg)](https://www.python.org/)
[![Platform: Windows](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6.svg)](#instalaci%C3%B3n-y-ejecuci%C3%B3n-desde-github-laptop-de-laboratorio)
[![Standards: LSL 1.18 · XDF · EDF+](https://img.shields.io/badge/Standards-LSL%201.18%20%C2%B7%20XDF%20%C2%B7%20EDF%2B-0f766e.svg)](#capacidades-principales)

Developed at the **Behavioral Modeling and Neuromarketing Laboratory (BELAP)** — *Scientific Research Institute, Universidad Andina del Cusco (UAC)*.

</div>

---

## Capacidades principales / Core Features

- **Adquisición real multipanel (100 % offline, sin datos simulados):** enlace C nativo a `liblsl 1.18` (`libs/lsl.dll`), monitoreo simultáneo de hasta **3 streams LSL** (EEG + Bitbrain Ring + Eye Tracking), detección rápida de hardware local Windows (API nativa Bluetooth `Bthprops.cpl`, Registro `SERIALCOMM`, puertos COM, USB Tobii y procesos puente `SennsLite` / `Tobii Manager`) y grabación sincronizada **XDF 1.0** (`.xdf` / `.xdfz`) en nomenclatura BIDS.
- **Análisis EEG (`XDF / XDFZ / EDF / EDF+`):** limpieza automática de canales auxiliares (`33` / misc), filtrado fase cero con *reflection padding* (`0.1–30 Hz`, notch `50/60 Hz`), detección de canales planos/saturados antes de **CAR**, detección de segmentos artefactuales, **PSD** absoluto/relativo global y por condición, Asimetría Alpha Frontal (**FAA** por pares bilaterales reales `F4-F3` / `Fp2-Fp1` / `AF8-AF7`), curvas **ERP N200/P300** y exportación `.xlsx`.
- **Análisis Bitbrain Ring (`32 SPS`):** descomposición **EDA** tónica (`SCL`) y fásica (`SCR`), respuestas SCR ligadas a eventos (`+1 a +5 s`), filtrado **BVP/PPG** con detección parabólica de latidos (`HR` / `IBI` / `SDNN` / `RMSSD`), rechazo de artefactos de movimiento por **ACC ±4G** y exportación `.xlsx`.
- **Eye-Tracking Multimodal (`Tobii Pro Spark` y `Glasses 3`):** soporte para `.tsv`/`.csv` de **Tobii Pro Spark / Lab** y carpetas de **Tobii Pro Glasses 3**, recorte **ROI** aislado, AOIs rectangulares y poligonales, Mapa de Calor interactivo + Scanpath Replay, fusión temporal con XDF, Comparador A/B, Lotes, PDF y Excel.
- **Auditoría de sincronización e integridad:** verificación cuantitativa de frecuencias efectivas, huecos, muestras perdidas estimadas, jitter P95, `ClockOffset` y solapamiento temporal multimodal.
- **Gestión científica (`SQLite`):** estudios, participantes anónimos y sesiones experimentales con exportación CSV *tidy* lista para **R / SPSS / JASP**.

---

## Equipamiento soportado

| Equipo | Modalidad | Especificaciones técnicas verificadas |
|---|---|---|
| **Bitbrain Diadem** | EEG seco (12 ch) + IMU 9 ejes | `AF7, Fp1, Fp2, AF8, F3, F4, P3, P4, PO7, O1, O2, PO8` (`REF=A1`, `GND=Fpz`), `256 SPS`, `24 bits`, `DC–40 Hz` |
| **Bitbrain Versatile EEG** | EEG semi-seco (32 ch) + IMU + Trigger | `Fp1..O2` (10-10), `256 SPS`, `24 bits`, `DC–70 Hz` |
| **Bitbrain Ring** | EDA + BVP/PPG + ACC 3 ejes | `EDA 0.1–100 µS`, `BVP 0–250 bpm`, `ACC ±4G`, `32 SPS`, `16 bits`, `DC–16 Hz` |
| **Tobii Pro Spark** | Eye Tracker de pantalla (USB) | `33 / 60 Hz`, importación TSV + soporte LSL / Tobii SDK |
| **Tobii Pro Glasses 3** | Eye Tracker wearable (Wi-Fi/LAN) | `50 / 100 Hz`, video de escena + mirada + pupila + IMU |

---

## Instalación y ejecución desde GitHub (Laptop de laboratorio)

### Opción A — Clonar con Git (recomendado: instalación + actualización en 1 clic)
1. Instala **Python 3.10 o superior (64-bit)** desde [python.org](https://www.python.org/downloads/) marcando *"Add Python to PATH"* y **Git para Windows**.
2. Clona el repositorio en tu laptop:
   ```powershell
   git clone https://github.com/Alfart18/belap-neurolab.git
   cd belap-neurolab
   ```
3. Haz doble clic en **`Instalar_en_Laptop.bat`** (crea el entorno virtual aislado `.venv` e instala todas las dependencias).
4. Abre la aplicación haciendo doble clic en **`NeuroLab.vbs`** (o **`NeuroLab.bat`** si deseas ver la consola técnica).
5. Para recibir futuras mejoras con un clic, haz doble clic en **`Actualizar_desde_GitHub.bat`**.

### Opción B — Descargar ZIP directo desde GitHub (sin usar comandos)
1. En GitHub pulsa **Code → Download ZIP** (o descarga el último paquete autocontenido desde la pestaña [**Releases**](https://github.com/Alfart18/belap-neurolab/releases) cuando haya una versión publicada).
2. Descomprime la carpeta en tu Escritorio o carpeta de trabajo.
3. Si descargaste el código fuente (`Code → Download ZIP`), ejecuta **`Instalar_en_Laptop.bat`** una sola vez y luego abre **`NeuroLab.vbs`**. *(Si descargaste el ZIP autocontenido desde **Releases**, abre directamente `NeuroLab.vbs` sin instalar Python).*

---

## Estructura del proyecto

```text
belap-neurolab/
├── backend/                     # Adquisición LSL, lectores XDF/EDF+, adaptadores, DSP, SQLite, API
│   └── adapters/                # Adaptadores de hardware (Bitbrain LSL, Tobii Screen)
├── frontend/                    # Interfaz clínica clara (HTML/CSS/JS + Plotly + Canvas HiDPI)
├── libs/                        # liblsl 1.18 nativo (lsl.dll)
├── scripts/                     # Empaquetador autocontenido Windows (build_portable_zip.py)
├── tests/                       # Suite formal unitaria e integración (test_belap_suite.py)
├── docs/                        # Documentación de arquitectura BELAP
├── .github/workflows/           # CI automático (Windows/Linux) + build de Releases portables
├── NeuroLab.py                  # Lanzador principal de ventana nativa de escritorio
├── NeuroLab.vbs / .bat          # Accesos directos de arranque en Windows
├── Instalar_en_Laptop.bat       # Instalador automático de .venv en Windows
├── Actualizar_desde_GitHub.bat  # Actualizador automático vía git pull
├── CITATION.cff                 # Metadatos de citación científica
├── LICENSE                      # Licencia MIT
├── pyproject.toml
└── requirements.txt
```

---

## Pruebas automatizadas

```bash
pip install -r requirements-dev.txt
python -m unittest discover -s tests -v
# o con pytest:
pytest
```

## Cómo citar este proyecto / Citation

Si utilizas **BELAP NeuroLab Desktop** en investigaciones académicas, utiliza el botón **"Cite this repository"** en GitHub o consulta [`CITATION.cff`](CITATION.cff).
