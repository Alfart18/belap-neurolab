# Recon Map — BELAP NeuroLab Clinical UI (FASE 1)

## 1. Fuentes analizadas
- Referencias clínicas de flujo multimodal (8 pantallas: configuración de estudio y sensores, gestor de archivos, ajustes globales, modal de dispositivo, verificación de sensores EEG 12ch, verificación de anillo GSR/BVP/ACC, grabación activa multimodal).
- Documentación pública oficial (Bitbrain Help Center / Download Center sobre *Sensors Checking*, *Data Manager*, *Study in process* y sincronización LSL/SD).

## 2. Inventario de Pantallas (`S01..S06`)

| ID | Pantalla | Propósito | Componentes clave | Estados |
|---|---|---|---|---|
| **S01** | **Dispositivos y Estudio** | Configurar ID de participante, estudio, carpeta y emparejar/seleccionar equipos | Strip de metadatos + `Guardar`, tabla `Sensores disponibles` (`+ Añadir`, BT, Editar, Quitar), flechas `→`/`←`, tabla `Participantes y sensores activos`, Simulador opcional, botón `Iniciar verificación →` | Vacío, con equipos, simulador activo, error BT/PC |
| **S02** | **Modal Configurar Dispositivo** | Alta y edición de perfil de equipo (12ch, 32ch, Ring, Tobii, etc.) | Selector de modelo, nombre, serial, asignación de participante, señales activas (con exclusión mutua), orden anatómico/sensor, layout 10-10 | Alta nueva, edición, validación |
| **S03** | **Verificación de Sensores** | Control de calidad en tiempo real pre-grabación | Leyenda de 5 estados (`Muy buena`, `Aceptable`, `Mala`, `Saturada`, `Sin medición`), lista lateral de equipos activos, mapa anatómico dinámico (Diadema 12ch/32ch o Mano Ring), osciloscopio oscuro `#262626`, filtros visuales (`Notch`, `1–30 Hz`, `Orden`, `Gain`), pie `← Volver` / `Iniciar grabación →` | Sin stream, EEG 12ch/32ch, Ring GSR/BVP/ACC, calidad degradada/saturada |
| **S04** | **Grabación Activa y Marcadores** | Registro sincronizado XDF + marcadores en vivo | Barra superior (`Iniciar`, `Detener`, timer, archivo BIDS, tamaño), panel izquierdo (`Streams LSL`, `Marcadores rápidos`, entrada personalizada + 5 atajos de teclado), auditoría de sincronización | En espera, grabando XDF, finalizado con auditoría |
| **S05** | **Análisis, Eye Tracking y Datos** | Procesamiento científico y exportación de sesiones | Gestor de grabaciones (`XDF`, `EDF+`, `CSV-Full/Lite`, `Sync`), análisis EEG (`PSD/FAA/ERP`), análisis Ring (`EDA/BVP/ACC`), Eye Tracking Tobii (`Carga`, `ROI/AOI`, `Resultados`), Experimentos y SQLite | Lista vacía, archivo cargado, resultados/exportación |
| **S06** | **Configuración** | Preferencias globales de adquisición y exportación | Frecuencia de red (`50/60 Hz`), modo CSV (`Full` / `Lite`), 5 teclas de marcadores | Guardado, error tecla duplicada |

## 3. Flujos Principales (`F01..F04`)
- **F01 (Conexión y Simulación):** `S01` -> Añadir/detectar equipo o activar Simulador -> Asignar a sesión -> `S03`.
- **F02 (Verificación Clínica):** `S03` -> Buscar LSL -> Seleccionar Diadema o Ring en panel izquierdo -> Verificar 5 niveles de calidad y trazos osciloscopio `#262626` -> `S04`.
- **F03 (Grabación y Marcadores):** `S04` -> Seleccionar streams -> Iniciar XDF -> Insertar marcadores (clic o teclado) -> Detener y auditar sincronización -> `S05`.
- **F04 (Limpieza, Análisis y Exportación):** `S05` -> Exportar `EDF+`/`CSV` o abrir en módulo EEG / Ring / Eye Tracking / Estudios SQLite.
