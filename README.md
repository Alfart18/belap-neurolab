# NeuroLab Desktop · Plataforma Multimodal BELAP (UAC)

Plataforma de escritorio para adquisición en tiempo real, sincronización multimodal, procesamiento de señales y análisis comportamental desarrollada para el **Laboratorio de Modelado Comportamental y Neuromarketing (BELAP)** — *Instituto Científico de Investigación, Universidad Andina del Cusco*.

---

## Capacidades principales

- **Adquisición real multipanel (sin simulaciones):** enlace C nativo a `liblsl 1.18` (`libs/lsl.dll`), monitoreo simultáneo de hasta **3 streams LSL** (EEG + Bitbrain Ring + Eye Tracking), detección de hardware local Windows (Bluetooth, COM y USB Tobii) y grabación sincronizada **XDF 1.0** (`.xdf` / `.xdfz`) en nomenclatura BIDS.
- **Análisis EEG (`Preprocesamiento · PSD · ERP`):** limpieza de canales auxiliares, filtrado fase cero con *reflection padding* (`0.1–30 Hz`, notch `50/60 Hz`), detección automática de canales planos/saturados antes de **CAR**, detección de segmentos artefactuales, **PSD** absoluto/relativo global y por condición, Asimetría Alpha Frontal (**FAA** por pares reales `F4-F3` / `Fp2-Fp1` / `AF8-AF7`), curvas **ERP N200/P300** y exportación `.xlsx`.
- **Análisis Bitbrain Ring (`32 SPS`):** descomposición **EDA** tónica (`SCL`) y fásica (`SCR`), respuestas SCR ligadas a eventos (`+1 a +5 s`), filtrado **BVP/PPG** con detección parabólica de latidos (`HR`/`IBI`/`SDNN`/`RMSSD`), rechazo de artefactos de movimiento por **ACC ±4G** y exportación `.xlsx`.
- **Eye-Tracking Multimodal (`Tobii Pro Spark` y `Glasses 3`):** soporte para exportaciones `.tsv`/`.csv` de **Tobii Pro Spark / Lab** y sesiones de **Tobii Pro Glasses 3**, recorte **ROI** aislado, AOIs rectangulares y poligonales, Mapa de Calor interactivo + Scanpath Replay, fusión temporal con XDF, Comparador A/B, Lotes, PDF y Excel.
- **Auditoría de sincronización e integridad:** verificación cuantitativa de frecuencias efectivas, huecos, muestras perdidas, jitter P95, `ClockOffset` y solapamiento temporal multimodal.
- **Gestión científica (`SQLite`):** registro estructurado de estudios, participantes anónimos y sesiones vinculadas, con exportación CSV *tidy* lista para **R / SPSS / JASP**.

---

## Equipamiento soportado

| Equipo | Modalidad | Especificaciones clave |
|---|---|---|
| **Bitbrain Diadem** | EEG seco (12 ch) + IMU 9 ejes | `AF7, Fp1, Fp2, AF8, F3, F4, P3, P4, PO7, O1, O2, PO8` (`REF=A1`, `GND=Fpz`), `256 SPS`, `24 bits`, `DC–40 Hz` |
| **Bitbrain Versatile EEG** | EEG semi-seco (32 ch) + IMU + Trigger | `Fp1..O2` (10-10), `256 SPS`, `24 bits`, `DC–70 Hz` |
| **Bitbrain Ring** | EDA + BVP/PPG + ACC 3 ejes | `EDA 0.1–100 µS`, `BVP 0–250 bpm`, `ACC ±4G`, `32 SPS`, `16 bits`, `DC–16 Hz` |
| **Tobii Pro Spark** | Eye Tracker de pantalla (USB) | `33 / 60 Hz`, importación TSV + soporte LSL / Tobii SDK |
| **Tobii Pro Glasses 3** | Eye Tracker wearable (Wi-Fi/LAN) | `50 / 100 Hz`, video de escena + mirada + pupila + IMU |

---

## Estructura del proyecto

```text
NeuroLab_Desktop/
├── backend/                  # Adquisición LSL, adaptadores, DSP EEG/Ring/Tobii, SQLite, API
│   └── adapters/             # Adaptadores independientes (Bitbrain LSL, Tobii Screen)
├── frontend/                 # Interfaz clínica clara (HTML/CSS/JS + Plotly + Canvas HiDPI)
├── libs/                     # liblsl 1.18 nativo (lsl.dll)
├── scripts/                  # Empaquetador portable (build_portable_zip.py)
├── tests/                    # Suite unitaria e integración (test_belap_suite.py)
├── docs/                     # Documentación técnica de arquitectura
├── NeuroLab.py               # Lanzador principal de ventana nativa de escritorio
├── NeuroLab.vbs / .bat       # Accesos directos de arranque en Windows
├── Instalar_en_Laptop.bat    # Instalador rápido con .venv en Windows
├── Actualizar_desde_GitHub.bat # Actualiza cambios con git pull en la laptop
├── pyproject.toml
└── requirements.txt
```

---

## Instalación y ejecución desde GitHub (Laptop de laboratorio)

### Opción A — Clonar con Git (recomendado para recibir mejoras en 1 clic)
1. Instala **Python 3.10 o superior (64-bit)** (marcando *Add Python to PATH*) y **Git para Windows**.
2. Clona el repositorio y entra a la carpeta:
   ```bash
   git clone https://github.com/Alfart18/belap-neurolab.git
   cd belap-neurolab
   ```
3. Haz doble clic en `Instalar_en_Laptop.bat` (crea `.venv` local e instala las dependencias).
4. Abre la aplicación con doble clic en `NeuroLab.vbs` (o `NeuroLab.bat` para ver consola).
5. Cuando subamos nuevas mejoras a GitHub, solo haz doble clic en `Actualizar_desde_GitHub.bat`.

### Opción B — Descargar ZIP directo desde GitHub (sin instalar Git)
1. En la página del repositorio en GitHub pulsa **Code → Download ZIP** y extrae el archivo en tu laptop.
2. Asegúrate de tener **Python 3.10+ (64-bit)** con *Add Python to PATH* activado.
3. Haz doble clic en `Instalar_en_Laptop.bat`.
4. Abre la aplicación con doble clic en `NeuroLab.vbs`.

---

## Pruebas automatizadas

```bash
pip install -r requirements-dev.txt
python -m unittest discover -s tests -v
# o con pytest:
pytest
```
