import urllib.request
import xml.etree.ElementTree as ET
import json
import os
from datetime import datetime, timezone

# URLs oficiales de datos abiertos (CNE / CRE)
URL_PLACES = "https://azurewebsites.net"
URL_PRICES = "https://azurewebsites.net"

# Días máximos sin reportar antes de considerarla clausurada o inactiva
DIAS_MAXIMOS_INACTIVA = 15

def descargar_xml(url):
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
    with urllib.request.urlopen(req, timeout=60) as response:
        return response.read()

def detectar_marca(nombre):
    n = nombre.upper()
    marcas = [
        ("PEMEX", "Pemex"), ("MOBIL", "Mobil"), ("SHELL", "Shell"),
        ("BP ", "BP"), ("BRITISH PETROLEUM", "BP"), ("G500", "G500"),
        ("OXXO", "Oxxo Gas"), ("REPSOL", "Repsol"), ("TOTAL", "TotalEnergies"),
        ("CHEVRON", "Chevron"), ("ARCO", "ARCO"), ("GULF", "Gulf"),
        ("VALERO", "Valero"), ("SUNOCO", "Sunoco"), ("76", "76"),
        ("PETRO SEVEN", "Petro-7"), ("PETRO-7", "Petro-7"), ("RENDICHICAS", "Rendichicas")
    ]
    for clave, marca_limpia in marcas:
        if clave in n:
            return marca_limpia
    return "Otra / Independiente"

def procesar():
    print("Descargando catálogos oficiales...")
    xml_places = descargar_xml(URL_PLACES)
    xml_prices = descargar_xml(URL_PRICES)

    root_places = ET.fromstring(xml_places)
    root_prices = ET.fromstring(xml_prices)

    # 1. Leer precios y filtrar clausuradas por antigüedad de reporte
    ahora = datetime.now(timezone.utc)
    precios_dict = {}

    for place in root_prices.findall('place'):
        place_id = place.get('place_id')
        precios = {}
        vigente = False

        for gas in place.findall('gas_price'):
            tipo = gas.get('type') # regular, premium, diesel
            update_str = gas.get('update_time')
            try:
                valor = float(gas.text)
            except (ValueError, TypeError):
                continue

            # Validar fecha de actualización (formato ISO: 2026-12-21T18:00:00Z o similar)
            if update_str:
                try:
                    fecha_reporte = datetime.fromisoformat(update_str.replace('Z', '+00:00'))
                    if fecha_reporte.tzinfo is None:
                        fecha_reporte = fecha_reporte.replace(tzinfo=timezone.utc)
                    dias_sin_reportar = (ahora - fecha_reporte).days
                    if dias_sin_reportar <= DIAS_MAXIMOS_INACTIVA:
                        vigente = True
                        precios[tipo] = valor
                except ValueError:
                    # Si el XML no trae fecha en ese nodo, conservar precio si es válido
                    if 10.0 < valor < 45.0:
                        vigente = True
                        precios[tipo] = valor
            else:
                if 10.0 < valor < 45.0:
                    vigente = True
                    precios[tipo] = valor

        if vigente and precios:
            precios_dict[place_id] = precios

    # 2. Cruzar con ubicaciones y nombres
    estaciones_finales = []
    for place in root_places.findall('place'):
        place_id = place.get('place_id')
        if place_id not in precios_dict:
            continue # Descartada por no tener precios vigentes (clausurada/inactiva)

        nombre_elem = place.find('name')
        cre_id_elem = place.find('cre_id')
        loc_elem = place.find('location')

        if nombre_elem is None or loc_elem is None:
            continue

        x_elem = loc_elem.find('x') # Longitud
        y_elem = loc_elem.find('y') # Latitud
        if x_elem is None or y_elem is None:
            continue

        try:
            lng = float(x_elem.text)
            lat = float(y_elem.text)
            # Filtrar coordenadas fuera de México
            if not (14.0 <= lat <= 33.0 and -118.5 <= lng <= -86.0):
                continue
        except (ValueError, TypeError):
            continue

        nombre = nombre_elem.text.strip()
        estaciones_finales.append({
            "id": place_id,
            "permiso": cre_id_elem.text.strip() if cre_id_elem is not None and cre_id_elem.text else "",
            "nombre": nombre,
            "marca": detectar_marca(nombre),
            "lat": round(lat, 6),
            "lng": round(lng, 6),
            "precios": precios_dict[place_id]
        })

    # 3. Guardar JSON optimizado (sin espacios extra para que pese menos en Android)
    salida = {
        "actualizado_utc": ahora.strftime("%Y-%m-%d %H:%M:%S"),
        "total_activas": len(estaciones_finales),
        "estaciones": estaciones_finales
    }

    with open("gasolineras.json", "w", encoding="utf-8") as f:
        json.dump(salida, f, ensure_ascii=False, separators=(',', ':'))

    print(f"Proceso terminado. Estaciones activas guardadas: {len(estaciones_finales)}")

if __name__ == "__main__":
    procesar()
