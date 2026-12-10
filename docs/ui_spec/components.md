# Component Specs — BELAP NeuroLab UI (FASE 1)

- **TopNavBar:** altura `58px`, fondo `surface` (`#ffffff`), borde inferior `border` (`#e2e8f0`), 4 pestañas principales tipo píldora (`1. Dispositivos`, `2. Sensores`, `3. Grabación`, `4. Análisis y Datos`) + botón `Configuración` + menú desplegable/secundario para módulos avanzados (`EEG`, `Ring`, `Eye Tracking`, `Experimentos`, `Estudios SQLite`) + marca `BELAP NeuroLab` a la derecha.
- **ClinicalButton:** variantes `primary` (`bg: accent`, `text: on-accent`), `secondary` (`bg: surface`, `border: border-strong`), `danger` (`bg: danger`, `text: on-danger`), `ghost`. Radio `8px`, altura `34px` (`sm`) / `38px` (`md`).
- **QualityLegendBar:** 5 indicadores circulares (`10px`) con etiqueta clara (`Muy buena`, `Aceptable`, `Mala`, `Saturada`, `Sin medición`).
- **ClinicalOscilloscope:** canvas HiDPI `#262626`, grilla vertical `0–7 s`, círculos numerados de calidad a la izquierda, trazos ámbar `#f5b971` (EEG) con escala `120 µV` o 3 subpaneles `#1f2124` apilados (`GSR` `#38bdf8` / `BVP` `#fb7185` / `ACC` `#34d399`).
- **AnatomySvgStage:** SVG original BELAP (`diadem` 12ch con arcos y `GND`/`REF`, o `ring` mano con sensor translúcido y pads GSR/BVP activos).
