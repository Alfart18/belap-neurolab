# SPEC_SENNSLITE_CLONE.md — Auditoría Local y Especificación de Paridad (Bitbrain SennsLite V2.0)

> Todos los perfiles de hardware, pantallas, filtros, formatos de exportación, protocolos LSL y componentes de arquitectura de este documento fueron extraídos directamente de la instalación local verificada en `C:\bitbrain\sennslite` (**SennsLite V2.0 — October 2026**), sus archivos de configuración JSON, sus binarios/DLLs y su manual oficial (`Manual_SennsLite.pdf`, 81 págs., y `Readme.pdf`).

## 1. Descubrimiento Local (`C:\bitbrain\sennslite`)
- **Stack nativo:** C++ / Qt 6 (`Qt6Widgets.dll`, `Qt6Bluetooth.dll`, `Qt6SerialPort.dll`, `Qt6OpenGLWidgets.dll`, `Qt6Svg.dll`) + Qwt (`qwt.dll`) + FFmpeg + `liblsl 1.16.2` (`lsl.dll`).
- **Procesos y módulos:** `sennslite.exe`, `ikonapp.exe`, `bbt-finder-server.exe`, `bbt-connection-server.exe`, `usb_latency_optimizer.exe`, y unidades en `lib\units\` (`bbtacqunit`, `bbtsimunit`, `eegimpedanceunit`, `ringfilterunit`, `ppgunit`, `powerstatusunit`, `bbxwriterunit`, `filewriterunit`, `lslsignalsunit`, `lsleventsunit`, `usermarkerunit`, `lptraspberryunit`, `tickunit`).
- **Interoperabilidad `driver.dll`:** exporta clases C++ MSVC con *name mangling* (`BluetoothConnection`, `BleQtConnection`, `UsbConnection`, `DeviceFinder`, `Driver`, `MultiDriver`, `EegImpedances`, `Battery`, `CsvWriter`, `Importer`, `MkfilterWrapper`) sin cabeceras `.h` ni `.lib` públicas en la instalación.

## 2. 15 Perfiles de Hardware Oficiales Descubiertos
`bth_diadem_ec` (Diadem 12ch), `bth_diadem_b` (Air 8ch), `bth_motor_cap` (Hero 10ch), `ikon_back` (Ikon 5ch BLE), `ikon_snap` (Ikon Sleep 2ch+PPG BLE), `bth_ring` (Ring 32Hz GSR/BVP/ACC), `bth_biosensing` (Versatile Bio), `bth_cap_08`, `bth_cap_16`, `bth_cap_32`, `bth_cap_64` (dual 32ch), `bth_baby_cap_16`, `bth_baby_cap_32`, `versatile_plus_16`, `versatile_plus_32` (BT 256Hz / BT+SD hasta 2048Hz / USB hasta 1024Hz + DIO).

## 3. Flujos UI/UX, Filtros, Exportación y LSL
- **Módulos:** `Recording` (Estudio + `Device Settings` + `Define custom layout` 10-10 + multi-participante + Pre-flight PC Check) → `Sensors Checking` (5 colores calidad + mapa topográfico + osciloscopio + menú contextual con Notch 50/60 Hz, Butterworth Bandpass/High/Low y Re-ref Ikon) → `Study in process` (Start/Stop/Re-start, 5 teclas de marcadores, `Markers Log`, modo offline SD) → `Data Manager` (árbol `Dataset/Participant/SessionXX/RecordingSXXRYYY.bbx`, visor offline, SD import, exportación **EDF+ / CSV-Full / CSV-Lite + `info.json`**) → `Settings`.
- **Outlets LSL:** `<device>_eeg`, `<device>_imu`, `<device>_photodiode`, `<device>_din`, `<device>_dout`, `<device>_dio`, `<device>_exg`, `<device>_ppg`, `<device>_analog`, `<device>_signal` (Ring), con canal extra `n+1 = sequenceNumber`, además de `Start_Stop`, `Markers`, `Sync` (cada 10 s) y `{deviceID}_quality` (`1..4`).

Consulta el artefacto completo `SPEC_SENNSLITE_CLONE.md` para tablas detalladas y checklist de paridad.
