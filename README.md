# cuma_pdf2csv

**Extractor de Zonificaciones del CUMA Malvinas Argentinas**

Pipeline de extracción y normalización de las fichas de zonificación del Capítulo 8 del Código Urbano Municipal de Malvinas Argentinas (CUMA), Buenos Aires, Argentina. Transforma datos normativos no estructurados (PDF) en formatos abiertos y estructurados (JSON, CSV).

---

## Índice

- [Contexto](#contexto)
- [Origen de los datos](#origen-de-los-datos)
- [Estructura del proyecto](#estructura-del-proyecto)
- [Requisitos](#requisitos)
- [Uso](#uso)
- [Pipeline de extracción](#pipeline-de-extracción)
- [Datos extraídos](#datos-extraídos)
- [Esquema de campos](#esquema-de-campos)
- [Cobertura de extracción](#cobertura-de-extracción)
- [Zonas extraídas](#zonas-extraídas)
- [Limitaciones conocidas](#limitaciones-conocidas)
- [Licencia](#licencia)

---

## Contexto

El **Código Urbano de Malvinas Argentinas (CUMA)** es la normativa urbanística que regula el uso del suelo, la edificabilidad y la subdivisión en el Partido de Malvinas Argentinas, Provincia de Buenos Aires. Su **Capítulo 8** contiene las fichas de zonificación: documentos estructurados que definen, para cada zona del partido, los parámetros normativos como densidad máxima, Factor de Ocupación del Suelo (FOS), Factor de Ocupación Total (FOT), alturas, retiros, usos permitidos y servicios esenciales.

Este proyecto automatiza la extracción de esos datos desde el PDF normativo oficial, permitiendo su análisis, comparación y reutilización en sistemas GIS, planificación urbana y estudios de factibilidad.

## Origen de los datos

### Fuente primaria

| Dato | Detalle |
|------|---------|
| **Documento** | [Código Urbano de Malvinas Argentinas (CUMA)](https://www.malvinasargentinas.gob.ar/docs/biblioteca/planeamiento/CUMA.pdf) |
| **Texto ordenado** | Resolución IMDUVI 55/06 |
| **Capítulo** | 8 — Zonificación según Usos (págs. 111–170 del original) |
| **Organismo** | Instituto Municipal de Desarrollo Urbano, Vivienda e Infraestructura (IMDUVI) |
| **Municipio** | Malvinas Argentinas, Buenos Aires, Argentina |
| **Formato original** | PDF (escaneo digital con capa de texto) |
| **URL Original** | [malvinasargentinas.gob.ar/.../CUMA.pdf](https://www.malvinasargentinas.gob.ar/docs/biblioteca/planeamiento/CUMA.pdf) |

### Archivos fuente en `docs/`

| Archivo | Descripción | Tamaño |
|---------|-------------|--------|
| `malvinas_CUMA.pdf` | CUMA completo (texto ordenado Res. IMDUVI 55/06) | 3.8 MB |
| `cap8_zonificacion.pdf` | Capítulo 8 extraído (60 páginas, págs. 111–170) | 268 KB |
| `Zonificacion Tabla modelo.xlsx` | Modelo de tabla de referencia del comité | 12 KB |

### Preprocesamiento

El texto del PDF se extrae previamente con `pdfplumber` a un archivo de texto plano (`/tmp/cap8_text.txt`, 2841 líneas). Este archivo intermedio es el input del parser principal.

```python
# Extracción previa del texto (no incluida en el script principal)
import pdfplumber
with pdfplumber.open("docs/cap8_zonificacion.pdf") as pdf:
    for page in pdf.pages:
        text = page.extract_text()
```

## Estructura del proyecto

```
cuma_pdf2csv/
├── README.md                        # Este archivo
├── extract_zonificaciones.py        # Script principal de extracción
├── docs/
│   ├── malvinas_CUMA.pdf            # CUMA completo (fuente)
│   ├── cap8_zonificacion.pdf        # Capítulo 8 extraído
│   └── Zonificacion Tabla modelo.xlsx  # Modelo de referencia
└── output/
    ├── zonificaciones.json          # Datos extraídos (formato JSON)
    └── zonificaciones.csv           # Datos extraídos (formato CSV plano)
```

## Requisitos

- **Python 3.8+**
- **pdfplumber** (solo para la extracción previa del texto del PDF)
- El script principal (`extract_zonificaciones.py`) usa únicamente módulos de la biblioteca estándar (`re`, `json`, `csv`, `collections`)

### Instalación con entorno virtual (recomendado)

```bash
# Crear y activar entorno virtual
python3 -m venv venv
source venv/bin/activate    # Linux/macOS
# venv\Scripts\activate     # Windows

# Instalar dependencias
pip install -r requirements.txt
```

### Instalación directa

```bash
pip install pdfplumber
```

## Uso

### 1. Extraer texto del PDF (si no existe `/tmp/cap8_text.txt`)

```bash
python3 -c "
import pdfplumber
with pdfplumber.open('docs/cap8_zonificacion.pdf') as pdf:
    with open('/tmp/cap8_text.txt', 'w') as f:
        for i, page in enumerate(pdf.pages):
            f.write(f'===== PAGE {i+1} (PDF orig {i+111}) =====\n')
            text = page.extract_text()
            if text:
                f.write(text + '\n')
"
```

### 2. Ejecutar el extractor

```bash
python3 extract_zonificaciones.py
```

### 3. Resultados

Los resultados se generan en `output/`:

- **`zonificaciones.json`** — Datos completos con estructura jerárquica (indicadores duales como arrays)
- **`zonificaciones.csv`** — Tabla plana con indicadores aplanados en columnas `_A` y `_B`

---

## Pipeline de extracción

El script implementa un **parser de 2 pasadas** diseñado mediante un proceso de comité de expertos:

### Pasada 1: Segmentación por zonas

1. Lee el texto línea por línea
2. Detecta inicios de ficha por el marcador `1.Carácter`
3. Reconstruye el código de zona desde el encabezado previo (maneja códigos partidos como `CP2` + `a` → `CP2a`)
4. Recopila todo el texto hasta la siguiente ficha
5. Concatena fichas multi-página detectando marcadores `(Ficha N/M)`
6. Filtra pies de página, headers de página y encabezados repetidos

### Pasada 2: Extracción de atributos

Para cada zona segmentada, extrae mediante **regex y lógica de secciones**:

| Sección | Campos extraídos |
|---------|-----------------|
| **1. Carácter** | Texto descriptivo completo |
| **2.0 Indicadores Urbanísticos** | Densidad máxima (hab/Ha), FOS, FOT — con soporte para condiciones duales (agua o cloaca / agua y cloaca) y casos especiales (C1: por uso residencial/comercial) |
| **2.1 Subdivisión** | Superficie mín. parcela (m²), ancho mín. parcela (m), restricciones |
| **2.2 Arbolado externo** | Texto normativo |
| **2.3 Coeficiente de Absorción** | Valor numérico + texto |
| **2.4 Arbolado interno** | Texto normativo |
| **3. Del Edificio** | Inserción, altura máx. (m), retiros (frente/lateral/fondo: numérico + texto), premios, estacionamiento, carga y descarga |
| **4. Usos** | Predominantes, complementarios, condicionados, preexistentes, prohibidos |
| **5. Servicios Esenciales** | Códigos decodificados (A1, C1, E, AP, G, DP1, P1, etc.) |

### Manejo de casos especiales

- **Indicadores duales**: Zonas residenciales/comerciales con dos sets de indicadores según infraestructura (agua o cloaca vs. agua y cloaca)
- **Zonas C1**: Indicadores diferenciados por tipo de uso (residencial vs. comercial/administrativo) según PMNCMA
- **Secciones en la misma línea**: El PDF frecuentemente coloca `2.1 Subdivisión 2.2 Arbolado externo` en la misma línea; el parser busca valores directamente en el texto
- **Sub-marcadores pegados**: `3.aInserción`, `3.dPremios` sin espacio separador
- **Zonas "En trámite"**: DUP3 con datos mínimos
- **Zonas con remisión**: C1 remite al PMNCMA para varios campos
- **Separador decimal inconsistente**: Maneja tanto `,` como `.` como separador decimal

---

## Datos extraídos

### Formato JSON

Cada zona es un objeto con todos los campos, donde los indicadores urbanísticos son un **array** que puede contener 1 o 2 elementos (condiciones simples o duales):

```json
{
  "codigo": "R1",
  "articulo": "8.3.1.1",
  "nombre": "Residencial Jardín 1",
  "categoria": "Residencial",
  "subcategoria": "Jardín 1",
  "area": "Urbana",
  "caracter": "Comprende los tejidos de evolución cuyo sentido...",
  "indicadores": [
    {
      "condicion": "agua_o_cloaca",
      "densidad_max": 150.0,
      "densidad_texto": "150 hab/Ha",
      "fos_max": 0.5,
      "fot_max": 0.7,
      "notas": ""
    },
    {
      "condicion": "agua_y_cloaca",
      "densidad_max": 300.0,
      "densidad_texto": "300 hab/Ha",
      "fos_max": 0.5,
      "fot_max": 1.0,
      "notas": ""
    }
  ],
  "subdivision_sup_min_m2": 450.0,
  "subdivision_ancho_min_m": 15.0,
  "edificio_altura_max_m": 9.5,
  "edificio_retiro_frente_m": 3.5,
  "usos_predominantes": "Vivienda I, Vivienda II",
  "servicios_codigos": "A2;C2;E;AP;G;DP2;P2"
}
```

### Formato CSV

El CSV aplana los indicadores duales en columnas `_A` (primera condición) y `_B` (segunda condición):

| Columna | Ejemplo |
|---------|---------|
| `ind_condicion_A` | `agua_o_cloaca` |
| `ind_densidad_max_A` | `150` |
| `ind_fos_max_A` | `0.5` |
| `ind_fot_max_A` | `0.7` |
| `ind_condicion_B` | `agua_y_cloaca` |
| `ind_densidad_max_B` | `300` |
| `ind_fos_max_B` | `0.5` |
| `ind_fot_max_B` | `1.0` |

---

## Esquema de campos

### Campos principales

| Campo | Tipo | Descripción |
|-------|------|-------------|
| `codigo` | `str` | Código de zona (R1, C2, CP3a, DUP5, etc.) |
| `articulo` | `str` | Número de artículo CUMA (ej: 8.3.1.1) |
| `nombre` | `str` | Nombre descriptivo de la zona |
| `categoria` | `str` | Categoría: Residencial, Comercial, Industrial, Uso Específico, Corredor Vial, Especial, Urbanizable, Reserva Ensanche |
| `subcategoria` | `str` | Subcategoría según ZONA_META |
| `area` | `str` | Área: Urbana o Complementaria |
| `num_fichas` | `int` | Número de fichas/páginas del PDF |
| `caracter` | `str` | Sección 1: descripción del carácter de la zona |

### Indicadores urbanísticos (array)

| Campo | Tipo | Descripción |
|-------|------|-------------|
| `condicion` | `str` | `unica`, `agua_o_cloaca`, `agua_y_cloaca`, `uso_residencial`, `uso_comercial`, `a_determinar`, `texto_libre` |
| `densidad_max` | `float?` | Densidad máxima en hab/Ha |
| `densidad_texto` | `str` | Texto original de densidad |
| `fos_max` | `float?` | Factor de Ocupación del Suelo (0-1) |
| `fot_max` | `float?` | Factor de Ocupación Total |
| `notas` | `str` | Notas adicionales |

### Subdivisión

| Campo | Tipo | Descripción |
|-------|------|-------------|
| `subdivision_sup_min_m2` | `float?` | Superficie mínima de parcela (m²) |
| `subdivision_ancho_min_m` | `float?` | Ancho mínimo de parcela (m) |
| `subdivision_restricciones` | `str` | Restricciones especiales |

### Terreno

| Campo | Tipo | Descripción |
|-------|------|-------------|
| `arbolado_externo` | `str` | Requisitos de arbolado exterior |
| `coef_absorcion` | `float?` | Coeficiente de absorción (CA) |
| `coef_absorcion_texto` | `str` | Texto completo del CA |
| `arbolado_interno` | `str` | Requisitos de arbolado interior |

### Edificio

| Campo | Tipo | Descripción |
|-------|------|-------------|
| `edificio_insercion` | `str` | Tipo de inserción (perímetro libre, entre medianeras, etc.) |
| `edificio_altura_max_m` | `float?` | Altura máxima en metros |
| `edificio_altura_texto` | `str` | Texto de altura (incluye pisos, condiciones) |
| `edificio_retiro_frente_m` | `float?` | Retiro de frente en metros |
| `edificio_retiro_frente_texto` | `str` | Texto retiro frente (condiciones) |
| `edificio_retiro_lateral_m` | `float?` | Retiro lateral en metros |
| `edificio_retiro_lateral_texto` | `str` | Texto retiro lateral |
| `edificio_retiro_fondo_m` | `float?` | Retiro de fondo en metros |
| `edificio_retiro_fondo_texto` | `str` | Texto retiro fondo |
| `edificio_premios` | `str` | Premios por FOS, englobamiento, etc. |
| `edificio_estacionamiento` | `str` | Requisitos de estacionamiento |
| `edificio_carga_descarga` | `str` | Requisitos carga/descarga |

### Usos

| Campo | Tipo | Descripción |
|-------|------|-------------|
| `usos_predominantes` | `str` | Usos predominantes permitidos |
| `usos_complementarios` | `str` | Usos complementarios |
| `usos_condicionados` | `str` | Usos condicionados (ver Cap. 6) |
| `usos_preexistentes` | `str` | Usos preexistentes |
| `usos_prohibidos` | `str` | Usos prohibidos |

### Servicios

| Campo | Tipo | Descripción |
|-------|------|-------------|
| `servicios_texto` | `str` | Texto original de servicios |
| `servicios_codigos` | `str` | Códigos separados por `;` (A1, C1, E, AP, G, DP1, P1) |

#### Tabla de códigos de servicios esenciales

| Código | Significado |
|--------|-------------|
| A1 | Red de agua corriente |
| A2 | Provisión de agua (individual) |
| C1 | Red de cloacas |
| C2 | Desagüe individual (pozo absorbente) |
| C3 | Planta de tratamiento propia |
| E | Energía eléctrica domiciliaria |
| AP | Alumbrado público |
| G | Red de gas natural |
| DP1 | Desagüe pluvial por red |
| DP2 | Desagüe pluvial por cuneta |
| P1 | Pavimento (calzada) |
| P2 | Mejorado (calzada) |

---

## Cobertura de extracción

| Campo | Numérico | Texto | Cobertura |
|-------|:--------:|:-----:|:---------:|
| Carácter | — | 48/48 | 100% |
| Densidad máxima | 26/48 | 48/48 | 100% |
| FOS | 44/48 | — | 92% |
| FOT | 44/48 | — | 92% |
| Indicadores duales | 20/48 | — | 42% |
| Superficie mín. parcela | 20/48 | — | 42% |
| Ancho mín. parcela | 22/48 | — | 46% |
| Coef. absorción (CA) | 30/48 | — | 62% |
| Inserción | — | 48/48 | 100% |
| Altura | 31/48 | 46/48 | 96% |
| Retiro frente | 9/48 | 19/48 | 40% |
| Retiro lateral | 12/48 | 25/48 | 52% |
| Retiro fondo | 15/48 | 27/48 | 56% |
| Premios | — | 47/48 | 98% |
| Estacionamiento | — | 47/48 | 98% |
| Carga/descarga | — | 47/48 | 98% |
| Usos predominantes | — | 48/48 | 100% |
| Usos complementarios | — | 48/48 | 100% |
| Servicios esenciales | — | 48/48 | 100% |

> **Nota**: Los campos con cobertura parcial no indican error — muchas zonas especiales (DUP, UE) legítimamente carecen de valores numéricos, usando texto normativo como "No se exige", "A determinar", "Según Subdistritos PMNCMA", o "Según fórmula 0.5(L-20)".

---

## Zonas extraídas

### 48 zonas organizadas por categoría

| Categoría | Zonas | Cantidad |
|-----------|-------|:--------:|
| **Residencial** | R1, R2, R3, R4 | 4 |
| **Comercial** | C1, C2, C3, C4 | 4 |
| **Industrial** | I1, I2, I3, I4 | 4 |
| **Uso Específico** | UE1, UE2, UE3, UE4, UE5 | 5 |
| **Corredor Vial** | CP1, CP2a, CP2b, CP3a, CP3b, CP3c, CS | 7 |
| **Dist. Urb. Integral** | DUI1, DUI2, DUI3, DUI4, DUI5 | 5 |
| **Dist. Urb. Especial** | DUE1, DUE2, DUE3, DUE4, DUE5 | 5 |
| **Dist. Urb. Prioritaria** | DUP0–DUP10 | 11 |
| **Urbanizable** | U1, U2 | 2 |
| **Reserva Ensanche** | REU1 | 1 |
| | **Total** | **48** |

---

## Limitaciones conocidas

1. **Sección 6 (Delimitación)**: No se extrae — contiene descripciones geográficas extensas y no estructuradas que requieren procesamiento adicional.

2. **Usos como texto semi-estructurado**: La sección 4 (Usos) se extrae como texto, no como categorías individuales codificadas. El formato original (ej: `Comercial:a) I,II,III;b) I,II`) requiere un parser especializado por zona.

3. **Retiros con fórmulas**: Algunos retiros de fondo usan fórmulas como `Según fórmula 0.5(L-20)` — se preserva el texto pero no se calcula el valor numérico.

4. **Zonas "En trámite"**: DUP3 tiene datos mínimos ("En trámite") — esto refleja el estado real de la normativa, no un error de parseo.

5. **Layout 2 columnas del PDF**: Las fichas del CUMA están maquetadas en 2 columnas, lo que hace que `pdfplumber` concatene contenido izquierdo y derecho en la misma línea. El parser está diseñado para manejar esta situación.

---

## Licencia

Los datos normativos del CUMA son de acceso público. Este proyecto de extracción se distribuye bajo [MIT License](LICENSE).

---

*Desarrollado como parte del proyecto de normalización de datos urbanos del Partido de Malvinas Argentinas.*
