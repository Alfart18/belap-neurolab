<div align="center">

# BELAP NeuroLab Desktop

**Free, open-source, offline-first multimodal neurophysiology & eye-tracking platform.**  
Acquire real-time LSL/XDF streams, audit synchronization, and analyze EEG (`12 / 32 ch`), EDA/HRV/ACC, and Tobii Pro eye tracking — all locally with zero cloud uploads.

[![Latest Release](https://img.shields.io/github/v/release/Alfart18/belap-neurolab?label=Download&color=0077b6)](https://github.com/Alfart18/belap-neurolab/releases/latest)
[![BELAP CI](https://github.com/Alfart18/belap-neurolab/actions/workflows/ci.yml/badge.svg)](https://github.com/Alfart18/belap-neurolab/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Platform: Windows 10/11](https://img.shields.io/badge/Platform-Windows%2010%2F11%20x64-0078D6.svg)](https://github.com/Alfart18/belap-neurolab/releases/latest)
[![Standards: LSL 1.18 · XDF · EDF+](https://img.shields.io/badge/Standards-LSL%201.18%20%C2%B7%20XDF%20%C2%B7%20EDF%2B-0f766e.svg)](#core-capabilities)

Developed at the **Behavioral Modeling and Neuromarketing Laboratory (BELAP)** — *Scientific Research Institute, Universidad Andina del Cusco (UAC)*.

</div>

---

## Download & Install (Windows 10 / 11 64-bit)

No Python setup or command line is required for end users.

1. Go to [**GitHub Releases**](https://github.com/Alfart18/belap-neurolab/releases/latest).
2. Download **`BELAP-NeuroLab-Setup-x.y.z.exe`** and run the installer.
3. Launch **BELAP NeuroLab Desktop** from the Start Menu or Desktop shortcut.

> **Windows SmartScreen Note:** Because this is an independent open-source release without a commercial code-signing certificate, Windows Defender SmartScreen may display an "Unrecognized app" prompt on first launch. Click **More info → Run anyway** (or inspect and build from source below).
>
> **Portable Edition:** If you prefer running from a USB drive or without installing, download `BELAP-NeuroLab-Portable-x.y.z.zip` from the same Release page, extract it, and run `NeuroLab.vbs`.

### Where are recordings and study data saved?
- **Installed via `.exe`:** `Documents\BELAP_NeuroLab` (per-user writable directory; never touches `Program Files`).
- **Portable ZIP / Source checkout:** `datos_neurolab\` inside the application directory (overrideable via `NEUROLAB_DATA_DIR`).

---

## Core Capabilities

- **Real-Time Multimodal LSL Acquisition (Zero Simulated Data):** Native `liblsl 1.18` C interface (`libs/lsl.dll`), simultaneous live monitoring of up to **3 LSL streams** (EEG + Wearable Biosignals + Eye Tracking), real-time AC detrending for dry-electrode EEG monitors, native Windows hardware scanner (`Bthprops.cpl` Bluetooth API, Registry COM/USB detection, and `SennsLite` / `Tobii Manager` bridge detection), and **XDF 1.0** (`.xdf` / `.xdfz`) BIDS-style recording.
- **EEG Signal Processing (`XDF / XDFZ / EDF / EDF+`):** Drag-and-drop loader with native pure-Python **EDF/EDF+** parser (including TAL annotations), zero-phase reflection-padded bandpass/notch filtering (`0.1–30 Hz`, `50/60 Hz`), automatic flat/saturated channel exclusion prior to **CAR**, artifact segment flagging, global and condition-stratified **PSD**, Frontal Alpha Asymmetry (**FAA** on `F4-F3`, `Fp2-Fp1`, `AF8-AF7`), **N200/P300 ERP** curves, and `.xlsx` export.
- **Autonomic & Wearable Biosignals (`32 SPS` Ring / EDA / BVP / ACC):** Tonic (`SCL`) / phasic (`SCR`) electrodermal decomposition, event-locked SCRs (`+1 to +5 s`), **BVP/PPG** parabolic beat detection (`HR`, `IBI`, `SDNN`, `RMSSD` with sampling-rate cautions), 3-axis accelerometer motion-artifact masking (`±4G`), and `.xlsx` export.
- **Eye Tracking (`Tobii Pro Spark` & `Glasses 3`):** Direct `.tsv`/`.csv` import for screen eye trackers and recording-folder import for **Tobii Pro Glasses 3**, isolated **ROI** cropping, rectangular/polygonal AOIs, interactive HiDPI Heatmaps + Scanpath Replay, temporal XDF fusion, A/B Comparison, Batch Processing, PDF and Excel reporting.
- **Synchronization & Integrity Audit:** Quantitative verification of effective sampling rates, gaps, estimated dropped samples, P95 jitter, `ClockOffset`, and multimodal temporal overlap.
- **Local Research Database (`SQLite`):** Anonymous participant codes, studies, and linked experimental sessions with tidy CSV export ready for **R / SPSS / JASP**.

---

## Supported Hardware

| Device | Modality | Technical Profile |
|---|---|---|
| **Bitbrain Diadem** | Dry EEG (12 ch) + 9-axis IMU | `AF7, Fp1, Fp2, AF8, F3, F4, P3, P4, PO7, O1, O2, PO8` (`REF=A1`, `GND=Fpz`), `256 SPS`, `24-bit`, `DC–40 Hz` |
| **Bitbrain Versatile EEG** | Semi-dry EEG (32 ch) + IMU + Trigger | `Fp1..O2` (10-10), `256 SPS`, `24-bit`, `DC–70 Hz` |
| **Bitbrain Ring** | EDA + BVP/PPG + 3-axis ACC | `EDA 0.1–100 µS`, `BVP 0–250 bpm`, `ACC ±4G`, `32 SPS`, `16-bit`, `DC–16 Hz` |
| **Tobii Pro Spark** | Screen Eye Tracker (USB) | `33 / 60 Hz`, TSV import + LSL / Tobii Pro SDK support |
| **Tobii Pro Glasses 3** | Wearable Eye Tracker (Wi-Fi / LAN) | `50 / 100 Hz`, scene video + gaze + pupil + IMU |
| **Open EEG / LSL Devices** | Any LSL EEG stream or `.edf` / `.edf+` file | Standard `float32` LSL streams & European Data Format files |

---

## Run from Source (Developers & Contributors)

Requires **Python 3.10+ (64-bit)**.

```bash
git clone https://github.com/Alfart18/belap-neurolab.git
cd belap-neurolab
python -m venv .venv
.venv\Scripts\activate      # Windows
pip install -r requirements.txt
python NeuroLab.py
```

On Windows, developers can also run [`scripts/setup_dev.bat`](scripts/setup_dev.bat) once to create `.venv`, and launch via `NeuroLab.vbs` or `NeuroLab.bat`.

### Running Tests

```bash
pip install -r requirements-dev.txt
python -m unittest discover -s tests -v
# or:
pytest
```

### Building the Standalone Windows Installer Locally

```powershell
python scripts/build_portable_zip.py --stage-dir dist/stage --zip-out dist/BELAP-NeuroLab-Portable.zip
& "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" installer\neurolab.iss
```

---

## Project Structure

```text
belap-neurolab/
├── assets/                   # Application icon (neurolab.ico)
├── backend/                  # LSL acquisition, XDF/EDF+ readers, DSP, SQLite, HTTP API
│   └── adapters/             # Hardware adapters (Bitbrain LSL, Tobii Screen)
├── frontend/                 # Bright clinical desktop UI (HTML/CSS/JS + Plotly + HiDPI Canvas)
├── installer/                # Inno Setup 6 Windows installer definition (neurolab.iss)
├── libs/                     # Native liblsl 1.18 shared library (lsl.dll)
├── scripts/                  # Standalone runtime packager & developer helper scripts
├── tests/                    # Automated unit and integration test suite
├── docs/                     # Architecture documentation (Spanish)
├── .github/workflows/        # CI (Windows/Linux) + automated .exe/.zip Releases
├── NeuroLab.py               # Desktop window launcher
├── CITATION.cff              # Academic citation metadata
├── LICENSE                   # MIT License
└── pyproject.toml
```

---

## Resumen en Español

**BELAP NeuroLab Desktop** es una plataforma gratuita y de código abierto (licencia MIT) desarrollada por el **Laboratorio de Modelado Comportamental y Neuromarketing (BELAP)** del Instituto Científico de Investigación de la **Universidad Andina del Cusco**. Permite adquirir señales reales por LSL/XDF (sin datos simulados) y analizar **EEG (`.xdf`, `.edf`, `.edf+`)**, **EDA/BVP/ACC (Bitbrain Ring)** y **Eye Tracking (Tobii Pro Spark y Glasses 3)** de forma 100 % local. Para instalarla en Windows sin configurar Python, descarga **`BELAP-NeuroLab-Setup-x.y.z.exe`** desde [**Releases**](https://github.com/Alfart18/belap-neurolab/releases/latest). Consulta los detalles técnicos en [`docs/ARQUITECTURA_BELAP.md`](docs/ARQUITECTURA_BELAP.md).

---

## Citation & License

If you use **BELAP NeuroLab Desktop** in academic work, please use GitHub's **"Cite this repository"** button or [`CITATION.cff`](CITATION.cff).  
Released under the [MIT License](LICENSE).
