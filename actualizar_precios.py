import urllib.request
import ssl
import xml.etree.ElementTree as ET
import json
from datetime import datetime, timezone

# Endpoints oficiales del feed XML de precios y estaciones (CNE / antes CRE)
URLS_PLACES = [
    "https://publicacionexterna.azurewebsites.net/publicaciones/places"
]

URLS_PRICES = [
    "https://publicacionexterna.azurewebsites.net/publicaciones/prices"
]

DIAS_MAXIMOS_INACTIVA = 15

# Rangos válidos en pesos mexicanos (MXN) para descartar errores de dedo (ej. $1.50 o $99.99)
RANGOS_PRECIOS = {
    "regular": (16.0, 29.0),
    "premium": (18.0, 32.0),
    "diesel":  (18.0, 31.0)
}

def descargar_xml(lista_urls):
    # Ignorar errores de certificados SSL antiguos en servidores de gobierno
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE

    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
        'Accept': 'application/xml,text/xml,*/*'
    }

    for url in lista_urls:
        try:
            print(f"Intentando descargar desde: {url}")
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=90, context=ctx) as response:
                data = response.read()
                if b"<places" in data or b"<place" in data:
                    print(f"Descarga exitosa desde: {url}")
                    return data
        except Exception as e:
            print(f"Error con {url}: {e}")
    raise RuntimeError("No se pudo descargar el XML desde ninguna de las URLs oficiales.")

def detectar_marca(nombre):
    n = f" {nombre.upper()} "
    # Lista exhaustiva de marcas y franquicias que operan en México
    marcas = [
        ("COSTCO", "Costco Gas"),
        ("PEMEX", "Pemex"),
        ("MOBIL", "Mobil"),
        ("EXXON", "Mobil"),
        ("SHELL", "Shell"),
        (" BP ", "BP"),
        ("BRITISH PETROLEUM", "BP"),
        ("G500", "G500"),
        ("OXXO", "Oxxo Gas"),
        ("REPSOL", "Repsol"),
        ("TOTAL", "TotalEnergies"),
        ("CHEVRON", "Chevron"),
        ("ARCO", "ARCO"),
        ("GULF", "Gulf"),
        ("VALERO", "Valero"),
        ("SUNOCO", "Sunoco"),
        (" 76 ", "76"),
        ("PHILLIPS 66", "Phillips 66"),
        ("PETRO SEVEN", "Petro-7"),
        ("PETRO-7", "Petro-7"),
        ("PETRO 7", "Petro-7"),
        ("RENDICHICAS", "Rendichicas"),
        ("HIDROSINA", "Hidrosina"),
        ("LA GAS", "La Gas"),
        ("SERVIFACIL", "Servifácil"),
        ("SERVIFÁCIL", "Servifácil"),
        ("SORIANA", "Soriana Gas"),
        ("AKRON", "Akron"),
        ("REDCO", "Redco"),
        ("GASMART", "Gasmart"),
        ("CORPOGAS", "Corpogas"),
        ("FULLGAS", "Fullgas"),
        ("ORSON", "Orsan"),
        ("ORSAN", "Orsan"),
        ("NEXUM", "Nexum"),
        ("COMBUGAS", "Combugas"),
        ("CARVEL", "Carvel"),
        ("WINDSTAR", "Windstar"),
        ("US FUEL", "US Fuel"),
        ("CIRCLE K", "Circle K"),
        ("PETROMAX", "Petromax"),
        ("BLACK GOLD", "Black Gold"),
        ("ENERGEX", "Energex"),
        ("GAXSA", "Gaxsa"),
        ("KINO GAS", "Kino Gas"),
        ("MEGA GAS", "MegaGas"),
        ("MEGAGAS", "MegaGas"),
        ("OXIFUEL", "Oxifuel"),
        ("PETROMAYAB", "Petromayab"),
        ("RUTA", "Ruta"),
        ("SMARTGAS", "Smartgas"),
        ("SUPER CARGA", "Super Carga"),
        ("UNO ", "Uno")
    ]
    for clave, marca_limpia in marcas:
        if clave in n:
            return marca_limpia
    return "Independiente / Otra"

def precio_es_valido(tipo, valor):
    if tipo not in RANGOS_PRECIOS:
        return False
    minimo, maximo = RANGOS_PRECIOS[tipo]
    return minimo <= valor <= maximo

def procesar():
    xml_places = descargar_xml(URLS_PLACES)
    xml_prices = descargar_xml(URLS_PRICES)

    root_places = ET.fromstring(xml_places)
    root_prices = ET.fromstring(xml_prices)

    ahora = datetime.now(timezone.utc)
    precios_dict = {}

    for place in root_prices.findall('place'):
        place_id = place.get('place_id')
        precios = {}
        vigente = False

        for gas in place.findall('gas_price'):
            tipo = (gas.get('type') or "").lower().strip()
            update_str = gas.get('update_time')
            try:
                valor = float(gas.text)
            except (ValueError, TypeError):
                continue

            # 1. Filtrar precios atípicos o erróneos
            if not precio_es_valido(tipo, valor):
                continue

            # 2. Filtrar gasolineras clausuradas o inactivas por fecha de reporte
            if update_str:
                try:
                    fecha_reporte = datetime.fromisoformat(update_str.replace('Z', '+00:00'))
                    if fecha_reporte.tzinfo is None:
                        fecha_reporte = fecha_reporte.replace(tzinfo=timezone.utc)
                    if (ahora - fecha_reporte).days <= DIAS_MAXIMOS_INACTIVA:
                        vigente = True
                        precios[tipo] = round(valor, 2)
                except ValueError:
                    vigente = True
                    precios[tipo] = round(valor, 2)
            else:
                vigente = True
                precios[tipo] = round(valor, 2)

        if vigente and precios:
            precios_dict[place_id] = precios

    estaciones_finales = []
    for place in root_places.findall('place'):
        place_id = place.get('place_id')
        if place_id not in precios_dict:
            continue

        nombre_elem = place.find('name')
        cre_id_elem = place.find('cre_id')
        loc_elem = place.find('location')

        if nombre_elem is None or loc_elem is None or not nombre_elem.text:
            continue

        x_elem = loc_elem.find('x')
        y_elem = loc_elem.find('y')
        if x_elem is None or y_elem is None:
            continue

        try:
            lng = float(x_elem.text)
            lat = float(y_elem.text)
            # Validar que las coordenadas estén dentro de la República Mexicana
            if not (14.0 <= lat <= 33.0 and -118.5 <= lng <= -86.0):
                continue
        except (ValueError, TypeError):
            continue

        nombre = " ".join(nombre_elem.text.split())
        estaciones_finales.append({
            "id": place_id,
            "permiso": cre_id_elem.text.strip() if cre_id_elem is not None and cre_id_elem.text else "",
            "nombre": nombre,
            "marca": detectar_marca(nombre),
            "lat": round(lat, 6),
            "lng": round(lng, 6),
            "precios": precios_dict[place_id]
        })

    salida = {
        "actualizado_utc": ahora.strftime("%Y-%m-%d %H:%M:%S"),
        "total_activas": len(estaciones_finales),
        "estaciones": estaciones_finales
    }

    with open("gasolineras.json", "w", encoding="utf-8") as f:
        json.dump(salida, f, ensure_ascii=False, separators=(',', ':'))

    print(f"Éxito. Estaciones activas y válidas guardadas: {len(estaciones_finales)}")

if __name__ == "__main__":
    procesar()
