#!/usr/bin/env python3
"""
CUMA Cap. 8 — Extractor de Zonificaciones
==========================================

Extrae y normaliza los datos de las 48 fichas de zonificación del Capítulo 8
del Código Urbano de Malvinas Argentinas (CUMA), Resolución IMDUVI 55/06.

Arquitectura: Parser de 2 pasadas
----------------------------------
  PASADA 1 (segmentar_zonas):
    - Lee el texto plano extraído del PDF (via pdfplumber)
    - Detecta el inicio de cada ficha por el marcador "1.Carácter"
    - Reconstruye códigos de zona desde encabezados (maneja códigos partidos
      como CP2 + a → CP2a que ocurren por el layout 2 columnas del PDF)
    - Concatena fichas multi-página usando marcadores (Ficha N/M)

  PASADA 2 (procesar_zona → extract_*):
    - Para cada zona segmentada, extrae atributos de secciones 1 a 5
    - Usa regex adaptados a las variaciones del PDF (texto pegado,
      secciones en la misma línea, separadores decimales inconsistentes)

Secciones extraídas:
  1.  Carácter — Descripción textual del carácter urbanístico
  2.0 Indicadores Urbanísticos — Densidad (hab/Ha), FOS, FOT
      Soporta condiciones duales: agua_o_cloaca / agua_y_cloaca
      Soporta C1: uso_residencial / uso_comercial
  2.1 Subdivisión — superficie mínima (m²), ancho mínimo (m)
  2.2 Arbolado externo
  2.3 Coeficiente de absorción (CA)
  2.4 Arbolado interno
  3.  Del Edificio — inserción, altura (m), retiros (frente/lateral/fondo),
      premios, estacionamiento, carga y descarga
  4.  Usos — predominantes, complementarios, condicionados, preexistentes,
      prohibidos (texto semi-estructurado)
  5.  Servicios Esenciales — códigos (A1, C1, E, AP, G, DP1, P1, etc.)

Output:
  - output/zonificaciones.json  (estructura jerárquica, indicadores como array)
  - output/zonificaciones.csv   (tabla plana, indicadores en columnas _A/_B)

Uso:
  python3 extract_zonificaciones.py

Requisitos:
  - Python 3.8+ (solo stdlib: re, json, csv, collections)
  - Texto extraído del PDF en INPUT_FILE (ver README.md para instrucciones)

Fuente: CUMA, Cap. 8 — Zonificación según Usos (págs. 111-170)
         Texto Ordenado Resolución IMDUVI 55/06
         Municipio de Malvinas Argentinas, Buenos Aires, Argentina
"""

import re
import json
import csv
import sys
from pathlib import Path
from collections import OrderedDict

# ─── CONFIGURACIÓN ───────────────────────────────────────────────────────────

# Ruta al texto extraído del PDF (generado previamente con pdfplumber)
INPUT_FILE = "/tmp/cap8_text.txt"
# Directorio de salida para JSON y CSV
OUTPUT_DIR = Path(__file__).parent / "output"

# Inventario completo de los 48 códigos de zona del CUMA Cap. 8.
# Incluye códigos parciales (CP2, CP3) que el PDF separa en 2 líneas
# y deben reconstruirse con su sufijo (a, b, c) durante la segmentación.
CODIGOS_VALIDOS = {
    # Residenciales (4 zonas)
    'R1', 'R2', 'R3', 'R4',
    # Comerciales (4 zonas)
    'C1', 'C2', 'C3', 'C4',
    # Industriales (4 zonas)
    'I1', 'I2', 'I3', 'I4',
    # Uso Específico (5 zonas: cementerios, deportivo, educación, espacio verde)
    'UE1', 'UE2', 'UE3', 'UE4', 'UE5',
    # Corredores Viales (7 zonas) — CP2/CP3 tienen variantes a/b/c
    'CP1', 'CP2a', 'CP2b', 'CP3a', 'CP3b', 'CP3c', 'CS',
    # Distritos de Urbanización (DUI: Integral, DUE: Especial, DUP: Prioritaria)
    'DUI1', 'DUI2', 'DUI3', 'DUI4', 'DUI5',
    'DUE1', 'DUE2', 'DUE3', 'DUE4', 'DUE5',
    'DUP0', 'DUP1', 'DUP2', 'DUP3', 'DUP4', 'DUP5',
    'DUP6', 'DUP7', 'DUP8', 'DUP9', 'DUP10',
    # Urbanizables y Reserva
    'U1', 'U2', 'REU1',
    # Códigos parciales — se combinan con sufijo en la pasada 1
    'DUP',   # DUP0 a veces aparece solo como "DUP" en el PDF
    'CP2', 'CP3',  # Parciales: el PDF pone "CP2" en una línea y "a 8.3.5.2..." en la siguiente
}

# Códigos parciales de corredores que necesitan reconstrucción.
# En el PDF, el layout de 2 columnas hace que el código quede en una línea
# (ej: "CP2") y el sufijo en la siguiente (ej: "a 8.3.5.2. Corredor Principal 2 a").
CODIGOS_PARCIALES_CORREDOR = {'CP2', 'CP3'}

# Metadatos de cada zona: (categoría, subcategoría, área)
# Categoría: clasificación principal (Residencial, Comercial, etc.)
# Subcategoría: nombre descriptivo specific
# Área: zona urbana o complementaria según el CUMA
ZONA_META = {
    'R1':   ('Residencial', 'Jardín 1', 'Urbana'),
    'R2':   ('Residencial', 'Jardín 2', 'Urbana'),
    'R3':   ('Residencial', 'Jardín 3', 'Urbana'),
    'R4':   ('Residencial', 'Barrial', 'Urbana'),
    'C1':   ('Comercial', 'Centro de Partido', 'Urbana'),
    'C2':   ('Comercial', 'Centro de Localidad', 'Urbana'),
    'C3':   ('Comercial', 'Centro Barrial', 'Urbana'),
    'C4':   ('Comercial', 'Centro Nodal', 'Urbana'),
    'I1':   ('Industrial', 'Industrial 1', 'Complementaria'),
    'I2':   ('Industrial', 'Industrial 2 PI', 'Complementaria'),
    'I3':   ('Industrial', 'Industrial 3', 'Urbana'),
    'I4':   ('Industrial', 'Industrial Preexistente', 'Urbana'),
    'UE1':  ('Uso Específico', 'Cementerio 1', 'Urbana'),
    'UE2':  ('Uso Específico', 'Cementerio 2', 'Urbana'),
    'UE3':  ('Uso Específico', 'Deportivo', 'Urbana'),
    'UE4':  ('Uso Específico', 'Educación', 'Urbana'),
    'UE5':  ('Uso Específico', 'Espacio Verde Público', 'Urbana'),
    'CP1':  ('Corredor Vial', 'Principal 1', 'Urbana'),
    'CP2a': ('Corredor Vial', 'Principal 2a', 'Urbana'),
    'CP2b': ('Corredor Vial', 'Principal 2b', 'Urbana'),
    'CP3a': ('Corredor Vial', 'Principal 3a', 'Urbana'),
    'CP3b': ('Corredor Vial', 'Principal 3b', 'Urbana'),
    'CP3c': ('Corredor Vial', 'Principal 3c', 'Urbana'),
    'CS':   ('Corredor Vial', 'Secundario', 'Urbana'),
    'DUI1': ('Especial', 'Urb. Integral 1', 'Urbana'),
    'DUI2': ('Especial', 'Urb. Integral 2', 'Urbana'),
    'DUI3': ('Especial', 'Urb. Integral 3', 'Urbana'),
    'DUI4': ('Especial', 'Urb. Integral 4', 'Urbana'),
    'DUI5': ('Especial', 'Urb. Integral 5', 'Urbana'),
    'DUE1': ('Especial', 'Urb. Especial 1', 'Urbana'),
    'DUE2': ('Especial', 'Urb. Especial 2', 'Urbana'),
    'DUE3': ('Especial', 'Urb. Especial 3', 'Urbana'),
    'DUE4': ('Especial', 'Urb. Especial 4', 'Urbana'),
    'DUE5': ('Especial', 'Urb. Especial 5', 'Urbana'),
    'DUP0': ('Especial', 'Urb. Prioritaria 0 (Reserva)', 'Urbana'),
    'DUP':  ('Especial', 'Urb. Prioritaria 0 (Reserva)', 'Urbana'),
    'DUP1': ('Especial', 'Urb. Prioritaria 1', 'Urbana'),
    'DUP2': ('Especial', 'Urb. Prioritaria 2', 'Urbana'),
    'DUP3': ('Especial', 'Urb. Prioritaria 3', 'Urbana'),
    'DUP4': ('Especial', 'Urb. Prioritaria 4', 'Urbana'),
    'DUP5': ('Especial', 'Urb. Prioritaria 5', 'Urbana'),
    'DUP6': ('Especial', 'Urb. Prioritaria 6', 'Urbana'),
    'DUP7': ('Especial', 'Urb. Prioritaria 7', 'Urbana'),
    'DUP8': ('Especial', 'Urb. Prioritaria 8', 'Urbana'),
    'DUP9': ('Especial', 'Urb. Prioritaria 9', 'Urbana'),
    'DUP10': ('Especial', 'Urb. Prioritaria 10', 'Urbana'),
    'U1':   ('Urbanizable', 'Urbanizable 1', 'Urbana'),
    'U2':   ('Urbanizable', 'Urbanizable 2', 'Urbana'),
    'REU1': ('Reserva Ensanche', 'Reserva Ensanche Urbano 1', 'Complementaria'),
}


# ─── UTILIDADES ──────────────────────────────────────────────────────────────

def normalize_number(s):
    """Convierte texto numérico con coma o punto a float.
    
    El CUMA usa indistintamente coma y punto como separador decimal
    (ej: "0,5" y "0.5" aparecen en el mismo documento). Esta función
    normaliza ambos formatos al estándar Python (punto).
    
    Args:
        s: Texto con valor numérico (ej: "0,5", "3.50", "1500")
    
    Returns:
        float o None si el valor no es numérico
    """
    if s is None:
        return None
    s = s.strip().replace(',', '.')
    try:
        return float(s)
    except ValueError:
        return None


def clean_text(text):
    """Limpia texto removiendo saltos de línea internos y espacios múltiples.
    
    Necesario porque pdfplumber preserva los saltos de línea del layout
    de 2 columnas del PDF, generando texto fragmentado que necesita
    ser unificado para el parseo con regex.
    
    Args:
        text: Texto extraído del PDF con posibles saltos y espacios extra
    
    Returns:
        Texto limpio en una sola línea
    """
    if not text:
        return ""
    text = re.sub(r'\n+', ' ', text)
    text = re.sub(r'\s{2,}', ' ', text)
    return text.strip()


# ─── PASADA 1: SEGMENTAR POR ZONAS ──────────────────────────────────────────

def load_text(filepath):
    """Carga el texto extraído del PDF."""
    with open(filepath, 'r', encoding='utf-8') as f:
        return f.readlines()


def detect_codigo(line):
    """
    Determina si una línea de texto corresponde exactamente a un código de zona válido.
    
    Se utiliza para identificar el encabezado de las fichas en el PDF.
    
    Args:
        line: Línea de texto a evaluar.
    
    Returns:
        El código normalizado si es válido, de lo contrario None.
    """
    stripped = line.strip()
    if stripped in CODIGOS_VALIDOS:
        return stripped
    return None


def segmentar_zonas(lines):
    """
    Pasada 1: Segmenta el texto en bloques por zona.
    Retorna dict: {codigo: {articulo, nombre, fichas, texto_completo}}
    """
    zonas = OrderedDict()
    
    i = 0
    current_page_header_end = 0
    
    while i < len(lines):
        line = lines[i]
        
        # Detectar marcador de página
        if line.strip().startswith('===== PAGE'):
            current_page_header_end = i + 3  # Skip page header (3 lines)
            i += 1
            continue
        
        # Detectar inicio de ficha: "1.Carácter" o "1. Carácter"
        if re.match(r'^1\.?\s*Carácter', line.strip()):
            # Buscar el encabezado ANTES de esta línea (entre page header y aquí)
            header_lines = []
            for j in range(max(current_page_header_end, i - 10), i):
                header_lines.append(lines[j].strip())
            
            # Extraer código y artículo del encabezado
            codigo = None
            articulo = None
            nombre = None
            ficha_info = None
            
            for hl in header_lines:
                # Buscar código
                if not codigo:
                    c = detect_codigo(hl)
                    if c:
                        codigo = c
                
                # Buscar artículo
                m_art = re.match(r'^(8\.3\.\d+(?:\.\d+)*\.?)\s+(.*?)(?:\s*\(Ficha\s+(\d+/\d+)\))?$', hl)
                if m_art:
                    articulo = m_art.group(1).rstrip('.')
                    nombre = m_art.group(2).strip()
                    if m_art.group(3):
                        ficha_info = m_art.group(3)
                
                # Buscar artículo con sufijo de corredor al inicio: "a 8.3.5.2. Corredor..."
                m_art_suf = re.match(r'^([a-c])\s+(8\.3\.\d+(?:\.\d+)*\.?)\s+(.*?)(?:\s*\(Ficha\s+(\d+/\d+)\))?$', hl)
                if m_art_suf:
                    suffix = m_art_suf.group(1)
                    articulo = m_art_suf.group(2).rstrip('.')
                    nombre = m_art_suf.group(3).strip()
                    if m_art_suf.group(4):
                        ficha_info = m_art_suf.group(4)
                    # Combine partial code with suffix
                    if codigo and codigo in CODIGOS_PARCIALES_CORREDOR:
                        codigo = codigo + suffix
                
                # Buscar artículo con sufijo al final: "8.3.5.3. Corredor Principal 2 b b"
                m_art_trail = re.match(r'^(8\.3\.\d+(?:\.\d+)*\.?)\s+(.*?)\s+([a-c])\s*$', hl)
                if m_art_trail and not m_art:
                    articulo = m_art_trail.group(1).rstrip('.')
                    nombre = m_art_trail.group(2).strip()
                    suffix = m_art_trail.group(3)
                    if codigo and codigo in CODIGOS_PARCIALES_CORREDOR:
                        codigo = codigo + suffix
                
                # Buscar ficha info separada
                m_ficha = re.match(r'^\(Ficha\s+(\d+/\d+)\)$', hl)
                if m_ficha:
                    ficha_info = m_ficha.group(1)
            
            if not codigo:
                # Fallback: intentar detectar código en contexto más amplio
                for hl in header_lines:
                    m = re.match(r'^8\.3\.\d+(?:\.\d+)*\.?\s*\.?\s*(\w+)', hl)
                    if m and m.group(1) in CODIGOS_VALIDOS:
                        codigo = m.group(1)
                        break
            
            # Fallback 2: Try to reconstruct corridor codes from partial + context
            if codigo and codigo in CODIGOS_PARCIALES_CORREDOR:
                # Look for suffix in the artículo line
                for hl in header_lines:
                    m_suf = re.search(r'Corredor\s+(?:Principal|Secundario)\s+\d+\s*([a-c])', hl, re.IGNORECASE)
                    if m_suf:
                        codigo = codigo + m_suf.group(1)
                        break
            
            if not codigo or (codigo in CODIGOS_PARCIALES_CORREDOR):
                print(f"  ⚠️  No se detectó código en línea {i+1}, headers: {header_lines}")
                i += 1
                continue
            
            # Normalizar DUP -> DUP0
            if codigo == 'DUP':
                codigo = 'DUP0'
            
            # Determinar si es ficha continuación
            is_continuation = False
            if ficha_info:
                ficha_parts = ficha_info.split('/')
                if int(ficha_parts[0]) > 1:
                    is_continuation = True
            
            # Recopilar todo el texto de esta ficha hasta la siguiente
            ficha_text_lines = []
            j = i  # empezar desde "1.Carácter"
            while j < len(lines):
                next_line = lines[j]
                
                # Detectar fin de ficha: siguiente "1.Carácter" o marcador de siguiente página con nueva ficha
                if j > i and re.match(r'^1\.?\s*Carácter', next_line.strip()):
                    break
                
                # Detectar pie de página del CUMA
                if re.match(r'^\d+\s+Normativa Urbanística', next_line.strip()) or \
                   re.match(r'^Normativa Urbanística Municipal', next_line.strip()):
                    j += 1
                    continue
                
                # Saltar headers de página
                if next_line.strip().startswith('===== PAGE') or \
                   next_line.strip().startswith('CUMA |') or \
                   next_line.strip().startswith('Texto Ordenado'):
                    j += 1
                    continue
                
                # Saltar encabezados repetidos de zona (en fichas multi-página)
                if j > i:
                    stripped_next = next_line.strip()
                    if detect_codigo(stripped_next):
                        j += 1
                        continue
                    if re.match(r'^8\.3\.\d+', stripped_next):
                        j += 1
                        continue
                    if re.match(r'^\(Ficha\s+\d+/\d+\)$', stripped_next):
                        j += 1
                        continue
                
                ficha_text_lines.append(next_line)
                j += 1
            
            ficha_texto = ''.join(ficha_text_lines)
            
            if is_continuation and codigo in zonas:
                # Agregar texto a zona existente (fichas multi-página)
                zonas[codigo]['texto_completo'] += '\n' + ficha_texto
                zonas[codigo]['num_fichas'] += 1
            else:
                # Limpiar nombre de sufijos duplicados del PDF
                # ej: "Corredor Principal 2 b b" → "Corredor Principal 2b"
                if nombre:
                    nombre = re.sub(r'\s+(\w)\s+\1\s*$', r'\1', nombre)
                
                # Completar nombre vacío desde ZONA_META
                if not nombre and codigo in ZONA_META:
                    nombre = ZONA_META[codigo][1]
                
                zonas[codigo] = {
                    'codigo': codigo,
                    'articulo': articulo or '',
                    'nombre': nombre or '',
                    'texto_completo': ficha_texto,
                    'num_fichas': 1,
                }
            
            i = j
            continue
        
        i += 1
    
    return zonas


# ─── PASADA 2: EXTRAER ATRIBUTOS ────────────────────────────────────────────

def extract_section(texto, start_pattern, end_patterns):
    """Extrae el texto entre un patrón de inicio y el primero de los patrones de fin."""
    m_start = re.search(start_pattern, texto, re.IGNORECASE)
    if not m_start:
        return ""
    
    start_pos = m_start.end()
    end_pos = len(texto)
    
    for ep in end_patterns:
        m_end = re.search(ep, texto[start_pos:], re.IGNORECASE)
        if m_end:
            end_pos = min(end_pos, start_pos + m_end.start())
    
    return texto[start_pos:end_pos].strip()


def extract_caracter(texto):
    """1. Carácter — Descripción libre."""
    # Buscar desde "1.Carácter" hasta "2.Del Terreno" o "2.2 Indicadores"
    section = extract_section(
        texto,
        r'1\.?\s*Carácter\s*',
        [r'2\.?\s*Del\s+Terreno', r'2\.[0-2]\s+Indicadores']
    )
    return clean_text(section)


def extract_indicadores(texto):
    """2.0/2.2 Indicadores Urbanísticos — Extrae sets de Densidad, FOS, FOT."""
    indicadores = []
    
    # Buscar la sección de indicadores (Densidad, FOS, FOT)
    # Nota: El PDF a veces usa 2.0 y otras 2.2 para esta sección.
    section = extract_section(
        texto,
        r'2\.[02]\s+Indicadores\s+Urbanísticos',
        [r'2\.1\s+Subdivisión', r'2\.1\s+Sub', r'2\.[23]\s+', r'3\.?\s*Del\s+Edificio']
    )
    
    if not section:
        return indicadores
    
    # Limpiar texto de ruido del PDF (saltos de línea y espacios múltiples)
    section_clean = clean_text(section)

    # Caso especial: FOS pegado ("FOSmáximo:0,5") — normalizar
    section_clean = re.sub(r'FOS\s*máximo', 'FOS máximo', section_clean)
    section_clean = re.sub(r'FOT\s*máximo', 'FOT máximo', section_clean)
    
    # Caso especial: "A determinar"
    if re.search(r'A\s+determinar', section_clean, re.IGNORECASE):
        indicadores.append({
            'condicion': 'a_determinar',
            'densidad_max': None,
            'densidad_texto': 'A determinar',
            'fos_max': None,
            'fot_max': None,
            'notas': section_clean
        })
        return indicadores
    
    # Caso DUP simplificado: "Densidad:Una vivienda por parcela"
    m_simple_dens = re.search(r'Densidad[:\s]*(Una\s+vivienda\s+por\s+parcela)', section_clean, re.IGNORECASE)
    if m_simple_dens:
        fos = None
        fot = None
        m_fos = re.search(r'FOS[:\s]*([0-9][0-9,.]*)', section_clean)
        m_fot = re.search(r'FOT[:\s]*([0-9][0-9,.]*)', section_clean)
        if m_fos:
            fos = normalize_number(m_fos.group(1))
        if m_fot:
            fot = normalize_number(m_fot.group(1))
        indicadores.append({
            'condicion': 'unica',
            'densidad_max': None,
            'densidad_texto': 'Una vivienda por parcela',
            'fos_max': fos,
            'fot_max': fot,
            'notas': ''
        })
        return indicadores
    
    # Caso con condiciones duales (agua O cloaca / agua Y cloaca)
    # Buscar todos los pares Densidad-FOS-FOT
    densidades = re.findall(r'Densidad\s*(?:Máxima)?[:\s]*(\d+)\s*hab[/\s]*Ha', section_clean, re.IGNORECASE)
    # FOS/FOT: match digits with optional comma-decimal, but NOT trailing dots
    fos_vals = re.findall(r'FOS\s*máximo[:\s]*(\d+(?:[,]\d+)?)', section_clean, re.IGNORECASE)
    fot_vals = re.findall(r'FOT\s*máximo[:\s]*(\d+(?:[,.]\d+)?)', section_clean, re.IGNORECASE)
    
    # Caso C1 especial: "Para uso residencial" / "Para uso comercial"
    if 'Para uso residencial' in section_clean or 'Para uso comercial' in section_clean:
        # Parse C1's structure
        res_match = re.search(
            r'Para uso residencial[:\s]*Densidad\s*Máxima[:\s]*(\d+)\s*hab[/\s]*Ha[,;]\s*FOS\s*máximo[:\s]*([0-9,.]+)[,;]\s*FOT\s*máximo[:\s]*([0-9,.]+)',
            section_clean, re.IGNORECASE
        )
        com_match = re.search(
            r'Para uso comercial[^:]*[:\s]*Densidad\s*Máxima[:\s]*(\d+)\s*hab[/\s]*Ha[,;]\s*FOS\s*máximo[:\s]*([0-9,.]+)[,;]\s*FOT\s*máximo[:\s]*([0-9,.]+)',
            section_clean, re.IGNORECASE
        )
        if res_match:
            indicadores.append({
                'condicion': 'uso_residencial',
                'densidad_max': normalize_number(res_match.group(1)),
                'densidad_texto': f'{res_match.group(1)} hab/Ha',
                'fos_max': normalize_number(res_match.group(2)),
                'fot_max': normalize_number(res_match.group(3)),
                'notas': 'Para uso residencial (C1 - PMNCMA)'
            })
        if com_match:
            indicadores.append({
                'condicion': 'uso_comercial',
                'densidad_max': normalize_number(com_match.group(1)),
                'densidad_texto': f'{com_match.group(1)} hab/Ha',
                'fos_max': normalize_number(com_match.group(2)),
                'fot_max': normalize_number(com_match.group(3)),
                'notas': 'Para uso comercial, administrativo y áreas análogas (C1 - PMNCMA)'
            })
        return indicadores
    
    if len(densidades) >= 2:
        # Caso dual: agua O cloaca / agua Y cloaca
        condiciones = ['agua_o_cloaca', 'agua_y_cloaca']
        for idx in range(min(2, len(densidades))):
            fos = normalize_number(fos_vals[idx]) if idx < len(fos_vals) else None
            fot = normalize_number(fot_vals[idx]) if idx < len(fot_vals) else None
            indicadores.append({
                'condicion': condiciones[idx],
                'densidad_max': normalize_number(densidades[idx]),
                'densidad_texto': f'{densidades[idx]} hab/Ha',
                'fos_max': fos,
                'fot_max': fot,
                'notas': ''
            })
    elif len(densidades) == 1:
        fos = normalize_number(fos_vals[0]) if fos_vals else None
        fot = normalize_number(fot_vals[0]) if fot_vals else None
        indicadores.append({
            'condicion': 'unica',
            'densidad_max': normalize_number(densidades[0]),
            'densidad_texto': f'{densidades[0]} hab/Ha',
            'fos_max': fos,
            'fot_max': fot,
            'notas': ''
        })
    elif fos_vals or fot_vals:
        # Tiene FOS/FOT pero no densidad numérica
        fos = normalize_number(fos_vals[0]) if fos_vals else None
        fot = normalize_number(fot_vals[0]) if fot_vals else None
        indicadores.append({
            'condicion': 'unica',
            'densidad_max': None,
            'densidad_texto': section_clean[:100],
            'fos_max': fos,
            'fot_max': fot,
            'notas': section_clean
        })
    else:
        # Solo texto
        indicadores.append({
            'condicion': 'texto_libre',
            'densidad_max': None,
            'densidad_texto': section_clean[:200],
            'fos_max': None,
            'fot_max': None,
            'notas': section_clean
        })
    
    return indicadores


def extract_subdivision(texto):
    """2.1 Subdivisión — superficie mínima, ancho mínimo.
    
    NOTA: En el PDF, '2.1 Subdivisión' y '2.2 Arbolado externo' aparecen
    frecuentemente EN LA MISMA LÍNEA, lo que hace fallar la extracción por
    secciones. Por eso buscamos los valores directamente en el texto completo
    de la zona, acotado entre '2.1 Subdivisión' y '3.Del Edificio'.
    """
    result = {
        'superficie_min_m2': None,
        'ancho_min_m': None,
        'restricciones': ''
    }
    
    # Buscar el bloque amplio desde 2.1 hasta 3.Del Edificio
    m_start = re.search(r'2\.1\s+Subdivisión', texto, re.IGNORECASE)
    if not m_start:
        # Fallback: buscar directamente en todo el texto
        clean = clean_text(texto)
    else:
        # Tomar desde 2.1 hasta 3.Del Edificio
        end_pos = len(texto)
        m_end = re.search(r'3\.?\s*Del\s+Edificio', texto[m_start.start():])
        if m_end:
            end_pos = m_start.start() + m_end.start()
        clean = clean_text(texto[m_start.start():end_pos])
    
    # Superficie mínima — buscar en el contexto amplio
    m_sup = re.search(r'Superficie\s+mínima\s+(?:de\s+)?parcela[:\s]*(\d[\d.,]*)\s*m2?', clean, re.IGNORECASE)
    if m_sup:
        result['superficie_min_m2'] = normalize_number(m_sup.group(1))
    else:
        # Fallback: buscar "parcelas mínimas de X m2"
        m_sup2 = re.search(r'parcelas\s+míni?mas\s+de\s+(\d[\d.,]*)\s*m2?', clean, re.IGNORECASE)
        if m_sup2:
            result['superficie_min_m2'] = normalize_number(m_sup2.group(1))
    
    # Ancho mínimo
    m_ancho = re.search(r'Ancho\s+mínimo\s+(?:de\s+)?parcela[:\s]*(\d[\d.,]*)\s*m(?:etros)?', clean, re.IGNORECASE)
    if m_ancho:
        result['ancho_min_m'] = normalize_number(m_ancho.group(1))
    else:
        # Fallback: "ancho mínimo de X metros"
        m_ancho2 = re.search(r'ancho\s+mínimo\s+de\s+(\d[\d.,]*)\s*m', clean, re.IGNORECASE)
        if m_ancho2:
            result['ancho_min_m'] = normalize_number(m_ancho2.group(1))
    
    # Restricciones especiales
    restricciones = []
    if re.search(r'prohibid[ao]\s+la\s+divis', clean, re.IGNORECASE):
        restricciones.append('Prohibida la división por Ley PH')
    if re.search(r'no\s+se\s+permiten\s+nuevos\s+fraccionamientos', clean, re.IGNORECASE):
        restricciones.append('No se permiten nuevos fraccionamientos')
    if re.search(r'propiedad\s+horizontal', clean, re.IGNORECASE) and 'prohibid' not in clean.lower():
        restricciones.append('Por ley de propiedad horizontal')
    if re.search(r'5000\s*m2', clean):
        restricciones.append('Parcelas >5000 m2: ver normativa especial')
    if re.search(r'Según\s+Subdistritos', clean, re.IGNORECASE):
        restricciones.append('Según Subdistritos PMNCMA')
    if re.search(r'Decreto\s+Provincial\s+3736', clean, re.IGNORECASE):
        restricciones.append('Según Decreto Provincial 3736/91')
    
    result['restricciones'] = '; '.join(restricciones) if restricciones else ''
    
    return result


def extract_arbolado_externo(texto):
    """2.2 Arbolado externo."""
    section = extract_section(
        texto,
        r'2\.2\s+[Aa]rbolado\s+externo',
        [r'2\.[34]\s+', r'3\.?\s*Del\s+Edificio']
    )
    return clean_text(section) if section else ''


def extract_coef_absorcion(texto):
    """2.3 Coeficiente de absorción.
    
    NOTA: '2.3 Coeficiente de absorción' y '2.4 Arbolado interno' están
    frecuentemente EN LA MISMA LÍNEA. Buscamos CA directamente en el
    texto acotado entre 2.3 y 3.Del Edificio.
    """
    result = {
        'coef_absorcion': None,
        'ca_texto': ''
    }
    
    # Buscar desde 2.3 hasta 3.Del Edificio (zona amplia)
    m_start = re.search(r'2\.3\s+Coeficiente\s+de\s+absor', texto, re.IGNORECASE)
    if not m_start:
        # Fallback: buscar CA directamente en todo el texto
        m_ca = re.search(r'CA[:\s]*([0-9][0-9,.]*)', texto)
        if m_ca:
            result['coef_absorcion'] = normalize_number(m_ca.group(1))
            result['ca_texto'] = texto[m_ca.start():m_ca.end()+30].strip()
        return result
    
    end_pos = len(texto)
    m_end = re.search(r'3\.?\s*Del\s+Edificio', texto[m_start.start():])
    if m_end:
        end_pos = m_start.start() + m_end.start()
    
    section = clean_text(texto[m_start.start():end_pos])
    result['ca_texto'] = section
    
    # Extraer valor numérico de CA
    m_ca = re.search(r'CA[:\s]*([0-9][0-9,.]*)', section)
    if m_ca:
        result['coef_absorcion'] = normalize_number(m_ca.group(1))
    elif re.search(r'no\s+se\s+exige', section, re.IGNORECASE):
        result['ca_texto'] = 'No se exige'
    elif re.search(r'A\s+determinar', section, re.IGNORECASE):
        result['ca_texto'] = 'A determinar'
    
    return result


def extract_arbolado_interno(texto):
    """2.4 Arbolado interno."""
    section = extract_section(
        texto,
        r'2\.4\s+[Aa]rbolado\s+interno',
        [r'3\.?\s*Del\s+Edificio', r'3\.?\s*a\s+Inserción']
    )
    return clean_text(section) if section else ''


def extract_edificio(texto):
    """3. Del Edificio — inserción, altura, retiros, premios, estac., carga/desc.
    
    Los sub-marcadores (3.a, 3.b, 3.c, 3.d, 3.e, 3.f) frecuentemente están
    pegados al texto sin espacio (ej: '3.aInserción', '3.dPremios').
    Usamos búsqueda directa en el texto completo entre '3.Del Edificio' y '4.Usos'.
    """
    result = {
        'insercion': '',
        'altura_max_m': None,
        'altura_texto': '',
        'retiro_frente_m': None,
        'retiro_frente_texto': '',
        'retiro_lateral_m': None,
        'retiro_lateral_texto': '',
        'retiro_fondo_m': None,
        'retiro_fondo_texto': '',
        'premios': '',
        'estacionamiento': '',
        'carga_descarga': ''
    }
    
    # Extraer la sección completa 3.Del Edificio → 4.Usos
    m_start = re.search(r'3\.?\s*Del\s+Edificio', texto, re.IGNORECASE)
    if not m_start:
        return result
    
    end_pos = len(texto)
    m_end = re.search(r'4\.?\s*Usos', texto[m_start.end():])
    if m_end:
        end_pos = m_start.end() + m_end.start()
    
    ec = texto[m_start.end():end_pos]
    
    # Buscar Altura directamente
    m_alt = re.search(r'Altura\s+máxima[:\s]*([0-9][0-9,.]+)\s*m', ec, re.IGNORECASE)
    if m_alt:
        result['altura_max_m'] = normalize_number(m_alt.group(1))
        result['altura_texto'] = f'Altura máxima: {m_alt.group(1)} m'
    else:
        m_alt2 = re.search(r'Altura\s+máxima[:\s]*(.*?)(?=\n|3\.)', ec, re.IGNORECASE)
        if m_alt2:
            result['altura_texto'] = m_alt2.group(1).strip()[:100]
        else:
            # Buscar altura en metros o pisos
            m_alt3 = re.search(r'(\d+[,.]?\d*)\s*m(?:ts)?\.?\s*/\s*', ec)
            if m_alt3:
                result['altura_max_m'] = normalize_number(m_alt3.group(1))
                result['altura_texto'] = ec[m_alt3.start():m_alt3.end()+30].strip()[:80]
    
    # Buscar Inserción: el PDF usa 2 columnas (izq: inserción, der: altura)
    # La línea de encabezado tiene '3.aInserción. 3.b.Altura'
    # La línea siguiente tiene el contenido de ambos: 'Retiro de frente y de fondo Altura máxima:9,5m'
    m_ins = re.search(r'3\.?\s*a\.?\s*Inserción\.?\s*(.*?)(?=3\.?\s*b)', ec, re.IGNORECASE | re.DOTALL)
    if m_ins:
        ins_text = clean_text(m_ins.group(1))
        if ins_text:
            result['insercion'] = ins_text
        else:
            # Contenido está en la línea siguiente al header
            # Buscar línea después de '3.a...3.b' hasta 'Altura máxima' o '3.c'
            m_ins2 = re.search(r'3\.?\s*a\.?\s*Inserción.*?3\.?\s*b.*?\n(.*?)(?=Altura|\n)', ec, re.IGNORECASE)
            if m_ins2:
                ins_line = m_ins2.group(1).strip()
                # Tomar solo la parte izquierda (antes de 'Altura máxima')
                if 'Altura' in ins_line:
                    ins_line = ins_line[:ins_line.index('Altura')].strip()
                result['insercion'] = ins_line
    
    # Buscar Retiros directamente en el texto
    # Frente
    m_frente = re.search(r'(?:De\s+)?frente[:\s]*([0-9][0-9,.]+)\s*m', ec, re.IGNORECASE)
    if m_frente:
        result['retiro_frente_m'] = normalize_number(m_frente.group(1))
        result['retiro_frente_texto'] = f"{m_frente.group(1)} m"
    else:
        m_ft = re.search(r'(?:De\s+)?frente[:\s]*(no\s+se\s+exig[^.]*|[Cc]onstrucción\s+obligatoria[^.]*|[Ss]egún[^.]*)', ec, re.IGNORECASE)
        if m_ft:
            result['retiro_frente_texto'] = clean_text(m_ft.group(1))[:100]
    
    # Lateral — múltiples variantes: "Lateral:no se exige", "Lateral :4,15 por cada",
    # "Laterales:4,15m", "Lateral:obligatorio en un lateral 3,15 m",
    # "Lateral:6m", "Lateral :6 metros"
    m_lateral = re.search(
        r'Lateral(?:es)?\s*[:\s]*(?:obligatorio\s+en\s+un\s+lateral\s+)?([0-9][0-9,.]+)\s*(?:m(?:etros)?|por\b)',
        ec, re.IGNORECASE
    )
    if m_lateral:
        result['retiro_lateral_m'] = normalize_number(m_lateral.group(1))
        result['retiro_lateral_texto'] = f"{m_lateral.group(1)} m"
    else:
        # Fallback: buscar "Laterales:4,15m" (pegado)
        m_lat2 = re.search(r'Lateral(?:es)?\s*[:\s]*([0-9][0-9,.]+)', ec, re.IGNORECASE)
        if m_lat2:
            result['retiro_lateral_m'] = normalize_number(m_lat2.group(1))
            result['retiro_lateral_texto'] = f"{m_lat2.group(1)} m"
        else:
            m_lt = re.search(r'Lateral(?:es)?\s*[:\s]*(no\s+se\s+exig[^.\n]*|[Oo]bligatori[oa][^.\n]*)', ec, re.IGNORECASE)
            if m_lt:
                result['retiro_lateral_texto'] = clean_text(m_lt.group(1))[:100]
    
    # Fondo
    m_fondo = re.search(r'(?:De\s+)?fondo[:\s]*([0-9][0-9,.]+)\s*m', ec, re.IGNORECASE)
    if m_fondo:
        result['retiro_fondo_m'] = normalize_number(m_fondo.group(1))
        result['retiro_fondo_texto'] = f"{m_fondo.group(1)} m"
    else:
        m_fd = re.search(r'(?:De\s+)?fondo[:\s]*(según\s+[^.]*|no\s+se\s+exig[^.]*)', ec, re.IGNORECASE)
        if m_fd:
            result['retiro_fondo_texto'] = clean_text(m_fd.group(1))[:150]
    
    # Premios: buscar entre 3.d y 3.e
    m_premios = re.search(r'3\.?\s*d\.?\s*(?:Premios|Premium)[^\n]*(.*?)(?=3\.?\s*e)', ec, re.IGNORECASE | re.DOTALL)
    if m_premios:
        result['premios'] = clean_text(m_premios.group(1))[:300]
    else:
        # Buscar premios por contenido
        m_pr2 = re.search(r'(?:Por\s+(?:ancho|englobamiento|menor|cesión|localización|construir)[^.]+\.?)', ec, re.IGNORECASE)
        if m_pr2:
            result['premios'] = m_pr2.group(0).strip()[:300]
    
    # Estacionamiento: entre 3.e y 3.f — misma estructura 2 columnas
    m_est = re.search(r'3\.?\s*e\.?\s*(?:Estacionamiento)[^\n]*(.*?)(?=3\.?\s*f)', ec, re.IGNORECASE | re.DOTALL)
    if m_est:
        est_text = clean_text(m_est.group(1))
        if est_text:
            result['estacionamiento'] = est_text[:300]
        else:
            # Contenido en línea siguiente, tomar hasta 'Cuando corresponda'
            m_est2 = re.search(r'3\.?\s*e\.?\s*Estacionamiento.*?3\.?\s*f.*?\n(.*?)(?=\n)', ec, re.IGNORECASE)
            if m_est2:
                est_line = m_est2.group(1).strip()
                # Tomar parte izquierda (antes de 'Cuando corresponda')
                if 'Cuando corresponda' in est_line:
                    est_line = est_line[:est_line.index('Cuando corresponda')].strip()
                result['estacionamiento'] = est_line[:300]
    
    # Carga y descarga
    m_carga = re.search(r'3\.?\s*f\.?\s*(?:Carga\s+y\s+descarga)\s*(.*?)$', ec, re.IGNORECASE | re.DOTALL)
    if m_carga:
        result['carga_descarga'] = clean_text(m_carga.group(1))[:300]
    
    return result


def extract_usos(texto):
    """4. Usos — predominantes, complementarios, condicionados, preexistentes, prohibidos."""
    section = extract_section(
        texto,
        r'4\.?\s*Usos',
        [r'5\.?\s*Servicios\s+Esenciales', r'NOTA:']
    )
    
    result = {
        'predominantes': '',
        'complementarios': '',
        'condicionados': '',
        'preexistentes': '',
        'prohibidos': ''
    }
    
    if not section:
        return result
    
    sc = clean_text(section)
    
    # Split by uso type
    tipos = [
        ('predominantes', r'Usos?\s+Predominantes?[:\s]*'),
        ('complementarios', r'Usos?\s+Complementarios?[:\s]*'),
        ('condicionados', r'Usos?\s+[Cc]ondicionados?[:\s]*'),
        ('preexistentes', r'Usos?\s+[Pp]reexistentes?[:\s]*'),
        ('prohibidos', r'Usos?\s+[Pp]rohibidos?[:\s]*'),
    ]
    
    for key, pattern in tipos:
        m = re.search(pattern + r'(.*?)(?=Usos?\s+(?:Predomin|Complementa|[Cc]ondicion|[Pp]reexist|[Pp]rohib)|NOTA:|$)', sc, re.IGNORECASE)
        if m:
            result[key] = m.group(1).strip()
    
    return result


def extract_servicios(texto):
    """5. Servicios Esenciales — códigos."""
    section = extract_section(
        texto,
        r'5\.?\s*Servicios\s+Esenciales',
        [r'6\.?\s*Delimitación', r'7\.?\s*Observaciones']
    )
    
    result = {
        'servicios_texto': '',
        'servicios_codigos': []
    }
    
    if not section:
        return result
    
    clean = clean_text(section)
    result['servicios_texto'] = clean
    
    if 'Se definen en cada caso' in clean:
        result['servicios_codigos'] = ['CASO_PARTICULAR']
        return result
    
    # Extraer códigos
    codigos = re.findall(r'(?:A[12]|C[123]|E(?!l|n|s|q)|AP|G(?!u|a|r)|DP[12]|P[12])', clean)
    result['servicios_codigos'] = list(dict.fromkeys(codigos))  # Deduplicate preserving order
    
    return result


# ─── PASADA 2: PROCESAR TODAS LAS ZONAS ─────────────────────────────────────

def procesar_zona(codigo, zona_data):
    """Extrae todos los atributos de una zona."""
    texto = zona_data['texto_completo']
    meta = ZONA_META.get(codigo, ('Desconocida', '', ''))
    
    result = OrderedDict()
    
    # Header
    result['codigo'] = codigo
    result['articulo'] = zona_data['articulo']
    result['nombre'] = zona_data['nombre']
    result['categoria'] = meta[0]
    result['subcategoria'] = meta[1]
    result['area'] = meta[2]
    result['num_fichas'] = zona_data['num_fichas']
    
    # 1. Carácter
    result['caracter'] = extract_caracter(texto)
    
    # 2.0 Indicadores Urbanísticos
    result['indicadores'] = extract_indicadores(texto)
    
    # 2.1 Subdivisión
    subdivision = extract_subdivision(texto)
    result['subdivision_sup_min_m2'] = subdivision['superficie_min_m2']
    result['subdivision_ancho_min_m'] = subdivision['ancho_min_m']
    result['subdivision_restricciones'] = subdivision['restricciones']
    
    # 2.2 Arbolado externo
    result['arbolado_externo'] = extract_arbolado_externo(texto)
    
    # 2.3 Coeficiente de absorción
    ca = extract_coef_absorcion(texto)
    result['coef_absorcion'] = ca['coef_absorcion']
    result['coef_absorcion_texto'] = ca['ca_texto']
    
    # 2.4 Arbolado interno
    result['arbolado_interno'] = extract_arbolado_interno(texto)
    
    # 3. Del Edificio
    edificio = extract_edificio(texto)
    result.update({f'edificio_{k}': v for k, v in edificio.items()})
    
    # 4. Usos
    usos = extract_usos(texto)
    result.update({f'usos_{k}': v for k, v in usos.items()})
    
    # 5. Servicios Esenciales
    servicios = extract_servicios(texto)
    result['servicios_texto'] = servicios['servicios_texto']
    result['servicios_codigos'] = ';'.join(servicios['servicios_codigos'])
    
    return result


# ─── OUTPUT ──────────────────────────────────────────────────────────────────

def flatten_indicadores(zona_result):
    """Aplana los indicadores para CSV (usa columnas _A y _B para duales)."""
    flat = OrderedDict(zona_result)
    indicadores = flat.pop('indicadores', [])
    
    if len(indicadores) >= 1:
        ind = indicadores[0]
        flat['ind_condicion_A'] = ind.get('condicion', '')
        flat['ind_densidad_max_A'] = ind.get('densidad_max')
        flat['ind_densidad_texto_A'] = ind.get('densidad_texto', '')
        flat['ind_fos_max_A'] = ind.get('fos_max')
        flat['ind_fot_max_A'] = ind.get('fot_max')
        flat['ind_notas_A'] = ind.get('notas', '')
    else:
        flat['ind_condicion_A'] = ''
        flat['ind_densidad_max_A'] = None
        flat['ind_densidad_texto_A'] = ''
        flat['ind_fos_max_A'] = None
        flat['ind_fot_max_A'] = None
        flat['ind_notas_A'] = ''
    
    if len(indicadores) >= 2:
        ind = indicadores[1]
        flat['ind_condicion_B'] = ind.get('condicion', '')
        flat['ind_densidad_max_B'] = ind.get('densidad_max')
        flat['ind_densidad_texto_B'] = ind.get('densidad_texto', '')
        flat['ind_fos_max_B'] = ind.get('fos_max')
        flat['ind_fot_max_B'] = ind.get('fot_max')
        flat['ind_notas_B'] = ind.get('notas', '')
    else:
        flat['ind_condicion_B'] = ''
        flat['ind_densidad_max_B'] = None
        flat['ind_densidad_texto_B'] = ''
        flat['ind_fos_max_B'] = None
        flat['ind_fot_max_B'] = None
        flat['ind_notas_B'] = ''
    
    return flat


def export_csv(zonas_procesadas, filepath):
    """Exporta a CSV."""
    if not zonas_procesadas:
        return
    
    flattened = [flatten_indicadores(z) for z in zonas_procesadas]
    
    fieldnames = list(flattened[0].keys())
    
    with open(filepath, 'w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, quoting=csv.QUOTE_ALL)
        writer.writeheader()
        for row in flattened:
            writer.writerow(row)


def export_json(zonas_procesadas, filepath):
    """Exporta a JSON."""
    with open(filepath, 'w', encoding='utf-8') as f:
        json.dump(zonas_procesadas, f, ensure_ascii=False, indent=2)


# ─── MAIN ────────────────────────────────────────────────────────────────────

def main():
    print("=" * 70)
    print("🏙️  CUMA Cap. 8 — Extractor de Zonificaciones")
    print("   Comité de 3 expertos × 5 iteraciones")
    print("=" * 70)
    
    # Paso 1: Cargar texto
    print("\n📄 Cargando texto extraído...")
    lines = load_text(INPUT_FILE)
    print(f"   {len(lines)} líneas cargadas")
    
    # Paso 2: Segmentar zonas
    print("\n🔍 PASADA 1: Segmentando zonas...")
    zonas = segmentar_zonas(lines)
    print(f"   ✅ {len(zonas)} zonas detectadas:")
    for codigo, data in zonas.items():
        fichas = data['num_fichas']
        nombre = data['nombre'][:50]
        print(f"      {codigo:8s} | {nombre:50s} | {fichas} ficha(s)")
    
    # Paso 3: Extraer atributos
    print(f"\n🔧 PASADA 2: Extrayendo atributos (secciones 1-5)...")
    zonas_procesadas = []
    for codigo, zona_data in zonas.items():
        result = procesar_zona(codigo, zona_data)
        zonas_procesadas.append(result)
        
        # Mini reporte
        n_ind = len(result['indicadores'])
        has_caracter = '✅' if result['caracter'] else '❌'
        has_usos = '✅' if result['usos_predominantes'] else '❌'
        has_servicios = '✅' if result['servicios_codigos'] else '❌'
        print(f"   {codigo:8s} | Carácter:{has_caracter} | Ind.Urb:{n_ind} sets | Usos:{has_usos} | Serv:{has_servicios}")
    
    # Paso 4: Exportar
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    
    json_path = OUTPUT_DIR / "zonificaciones.json"
    csv_path = OUTPUT_DIR / "zonificaciones.csv"
    
    print(f"\n💾 Exportando...")
    export_json(zonas_procesadas, json_path)
    print(f"   ✅ JSON: {json_path}")
    
    export_csv(zonas_procesadas, csv_path)
    print(f"   ✅ CSV:  {csv_path}")
    
    # Resumen
    print(f"\n{'=' * 70}")
    print(f"📊 RESUMEN:")
    print(f"   Zonas extraídas:        {len(zonas_procesadas)}")
    print(f"   Con carácter:           {sum(1 for z in zonas_procesadas if z['caracter'])}")
    print(f"   Con indicadores num.:   {sum(1 for z in zonas_procesadas if z['indicadores'] and z['indicadores'][0].get('densidad_max'))}")
    print(f"   Con subdivisión:        {sum(1 for z in zonas_procesadas if z['subdivision_sup_min_m2'])}")
    print(f"   Con usos predominantes: {sum(1 for z in zonas_procesadas if z['usos_predominantes'])}")
    print(f"   Con servicios:          {sum(1 for z in zonas_procesadas if z['servicios_codigos'])}")
    print(f"{'=' * 70}")
    
    return zonas_procesadas


if __name__ == '__main__':
    main()
