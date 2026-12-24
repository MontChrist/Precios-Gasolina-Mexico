
import urllib.request
import ssl
import xml.etree.ElementTree as ET
import csv
import io
import json
import re
import unicodedata
import os

from datetime import datetime, timezone
from denue_integracion import actualizar_cache_denue


# ============================================================
# CONFIGURACION GENERAL
# ============================================================

URLS_PLACES = [
    "https://publicacionexterna.azurewebsites.net/publicaciones/places"
]

URLS_PRICES = [
    "https://publicacionexterna.azurewebsites.net/publicaciones/prices"
]

# Archivo opcional con equivalencias de permisos y marcas
ARCHIVO_MARCAS = "permisos_marcas.csv"

# Antiguedad maxima de los precios reportados
DIAS_MAXIMOS_INACTIVA = 15

# Rangos permitidos de precios en MXN
RANGOS_PRECIOS = {
    "regular": (16.0, 29.0),
    "premium": (18.0, 32.0),
    "diesel": (18.0, 31.0)
}

# Archivo JSON de salida
ARCHIVO_SALIDA = "gasolineras.json"


# ============================================================
# NORMALIZACION DE TEXTO
# ============================================================

def normalizar_texto(texto):

    if not texto:
        return ""

    texto = unicodedata.normalize("NFKD", str(texto))

    texto = "".join(
        c for c in texto
        if not unicodedata.combining(c)
    )

    texto = texto.upper()

    texto = re.sub(r"[^A-Z0-9]+", " ", texto)

    return " ".join(texto.split())


def normalizar_permiso(permiso):

    if not permiso:
        return ""

    return re.sub(
        r"\s+",
        "",
        str(permiso).strip().upper()
    )


# ============================================================
# CATALOGO DE MARCAS COMERCIALES
# ============================================================

# Se evalúan primero las denominaciones más específicas.
# Los límites de palabra evitan coincidencias accidentales.

REGLAS_MARCAS = [

    (r"\bCOSTCO\b|\bKIRKLAND\b", "Costco Gas"),

    (r"\bPEMEX\b", "Pemex"),

    (r"\bMOBIL\b|\bEXXON\b", "Mobil"),

    (r"\bSHELL\b", "Shell"),

    (r"\bBRITISH PETROLEUM\b|\bBP\b", "BP"),

    (r"\bG500\b", "G500"),

    (r"\bOXXO\s*GAS\b|\bOXXOGAS\b", "Oxxo Gas"),

    (r"\bREPSOL\b", "Repsol"),

    (r"\bTOTALENERGIES\b|\bTOTAL\b", "TotalEnergies"),

    (r"\bCHEVRON\b", "Chevron"),

    (r"\bARCO\b", "ARCO"),

    (r"\bGULF\b", "Gulf"),

    (r"\bVALERO\b", "Valero"),

    (r"\bSUNOCO\b", "Sunoco"),

    (r"\bPHILLIPS\s*66\b", "Phillips 66"),

    (r"\b76\b", "76"),

    (r"\bPETRO\s*-?\s*7\b|\bPETROSEVEN\b", "Petro-7"),

    (r"\bRENDICHICAS\b", "Rendichicas"),

    (r"\bHIDROSINA\b", "Hidrosina"),

    (r"\bLA\s*GAS\b", "La Gas"),

    (r"\bSERVIFACIL\b", "Servifácil"),

    (r"\bSORIANA\s*GAS\b", "Soriana Gas"),

    (r"\bAKRON\b", "Akron"),

    (r"\bREDCO\b", "Redco"),

    (r"\bGASMART\b", "Gasmart"),

    (r"\bCORPOGAS\b", "Corpogas"),

    (r"\bFULLGAS\b", "Fullgas"),

    (r"\bORSAN\b", "Orsan"),

    (r"\bNEXUM\b", "Nexum"),

    (r"\bCOMBUGAS\b", "Combugas"),

    (r"\bCARVEL\b", "Carvel"),

    (r"\bWINDSTAR\b", "Windstar"),

    (r"\bUS\s*FUEL\b", "US Fuel"),

    (r"\bCIRCLE\s*K\b", "Circle K"),

    (r"\bPETROMAX\b", "Petromax"),

    (r"\bBLACK\s*GOLD\b", "Black Gold"),

    (r"\bENERGEX\b", "Energex"),

    (r"\bGAXSA\b", "Gaxsa"),

    (r"\bKINO\s*GAS\b", "Kino Gas"),

    (r"\bMEGA\s*GAS\b|\bMEGAGAS\b", "MegaGas"),

    (r"\bOXIFUEL\b", "Oxifuel"),

    (r"\bPETROMAYAB\b", "Petromayab"),

    (r"\bSMARTGAS\b", "Smartgas"),

    (r"\bSUPER\s*CARGA\b", "Super Carga"),

    (r"\bUNO\b", "Uno"),

]


def detectar_marca(nombre):

    texto = normalizar_texto(nombre)

    for patron, marca in REGLAS_MARCAS:

        if re.search(patron, texto):

            return {
                "marca": marca,
                "fuente": "nombre_estacion",
                "confianza": "alta"
            }

    return {
        "marca": "No identificada",
        "fuente": "sin_coincidencia",
        "confianza": "ninguna"
    }


def normalizar_marca_catalogo(texto):

    if not texto:
        return None

    # Conservar el nombre comercial del catálogo.
    # No utilizar detectar_marca() para modificar marcas
    # que ya fueron verificadas manualmente.

    texto = " ".join(str(texto).strip().split())

    if len(texto) < 2 or len(texto) > 60:
        return None

    # Nombres comerciales protegidos.
    # Se normalizan únicamente para reconocer su escritura,
    # pero se devuelve siempre el nombre comercial correcto.

    marcas_protegidas = {
        "ENER": "Ener",
        "TOTAL GAS": "Total Gas",
        "ENERSER": "Enerser",
        "TOTALENERGIES": "TotalEnergies"
    }

    clave = normalizar_texto(texto)

    if clave in marcas_protegidas:
        return marcas_protegidas[clave]

    # Evitar guardar categorías genéricas como marcas.

    genericas = {
        "SIN MARCA",
        "NO APLICA",
        "INDEPENDIENTE",
        "OTRA",
        "OTRAS",
        "N A",
        "NA",
        "BANDERA BLANCA"
    }

    if clave in genericas:
        return None

    # Para las demás marcas se conserva el nombre
    # exactamente como aparece en el CSV.

    return texto


# ============================================================
# DESCARGA DE XML
# ============================================================

def obtener_contexto_ssl():

    # Se conserva la validación SSL.
    # No se deshabilita la verificación de certificados.

    return ssl.create_default_context()


def descargar_xml(lista_urls):

    ctx = obtener_contexto_ssl()

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 Chrome/120.0 Safari/537.36"
        ),
        "Accept": "application/xml,text/xml,*/*"
    }

    for url in lista_urls:

        try:

            print(f"Descargando: {url}")

            req = urllib.request.Request(
                url,
                headers=headers
            )

            with urllib.request.urlopen(
                req,
                timeout=90,
                context=ctx
            ) as response:

                data = response.read()

            # Verificar que realmente sea XML válido.
            root = ET.fromstring(data)

            if root is not None:

                print(f"Descarga XML exitosa: {url}")

                return data

        except Exception as e:

            print(f"Error descargando {url}: {e}")

    raise RuntimeError(
        "No se pudo descargar un XML válido."
    )


# ============================================================
# COMPATIBILIDAD CON XML CON O SIN NAMESPACE
# ============================================================

def nombre_elemento(elemento):

    return elemento.tag.split("}")[-1].lower()


def obtener_hijos(elemento, nombre):

    return [
        hijo for hijo in elemento
        if nombre_elemento(hijo) == nombre.lower()
    ]


def obtener_hijo(elemento, nombre):

    hijos = obtener_hijos(elemento, nombre)

    return hijos[0] if hijos else None


def obtener_texto(elemento, nombre):

    hijo = obtener_hijo(elemento, nombre)

    if hijo is None or hijo.text is None:
        return ""

    return hijo.text.strip()


def obtener_atributo(elemento, nombre):

    for clave, valor in elemento.attrib.items():

        if clave.split("}")[-1].lower() == nombre.lower():
            return valor

    return ""


def obtener_places(root):

    return [
        elemento
        for elemento in root.iter()
        if nombre_elemento(elemento) == "place"
    ]


# ============================================================
# CARGA DE EQUIVALENCIAS PERMISO -> MARCA
# ============================================================

def cargar_mapa_permisos_marcas():

    mapa = {}

    if not os.path.exists(ARCHIVO_MARCAS):

        print(
            "ADVERTENCIA: No existe permisos_marcas.csv. "
            "Las estaciones sin correspondencia verificada "
            "quedarán como 'No identificada'."
        )

        return mapa

    try:

        with open(
            ARCHIVO_MARCAS,
            "r",
            encoding="utf-8-sig",
            newline=""
        ) as archivo:

            muestra = archivo.read(4096)

            archivo.seek(0)

            try:

                dialecto = csv.Sniffer().sniff(
                    muestra,
                    delimiters=",;\t"
                )

            except csv.Error:

                dialecto = csv.excel

            lector = csv.DictReader(
                archivo,
                dialect=dialecto
            )

            if not lector.fieldnames:

                print("CSV sin encabezados válidos.")

                return mapa

            columnas = {
                normalizar_texto(columna): columna
                for columna in lector.fieldnames
                if columna
            }

            col_permiso = None
            col_marca = None

            for normalizada, original in columnas.items():

                if (
                    normalizada in ("PERMISO", "NO PERMISO", "NUMERO PERMISO")
                    or normalizada.startswith("NUMERO DE PERMISO")
                    or normalizada.startswith("CLAVE DE PERMISO")
                ):
                    col_permiso = original

                if (
                    normalizada in ("MARCA", "MARCA COMERCIAL")
                    or normalizada.startswith("MARCA COMERCIAL")
                ):
                    col_marca = original

            if not col_permiso or not col_marca:

                print(
                    "El CSV no contiene columnas reconocibles "
                    "de permiso y marca."
                )

                return mapa

            conflictos = 0

            for fila in lector:

                permiso = normalizar_permiso(
                    fila.get(col_permiso)
                )

                marca = normalizar_marca_catalogo(
                    fila.get(col_marca)
                )

                if not permiso or not marca:
                    continue

                if permiso in mapa and mapa[permiso] != marca:

                    conflictos += 1

                    print(
                        f"Conflicto en permiso {permiso}: "
                        "se conserva la primera marca."
                    )

                    continue

                mapa[permiso] = marca

            print(
                f"Equivalencias verificadas cargadas: {len(mapa)}"
            )

            if conflictos:
                print(f"Conflictos encontrados: {conflictos}")

    except Exception as e:

        print(f"Error leyendo catálogo de marcas: {e}")

    return mapa


# ============================================================
# IDENTIFICACION DE MARCAS
# ============================================================

def identificar_marca(nombre, permiso, mapa_permisos):

    permiso_normalizado = normalizar_permiso(permiso)

    # PRIORIDAD 1:
    # Equivalencia exacta de permiso previamente verificada.

    if permiso_normalizado in mapa_permisos:

        return {
            "marca": mapa_permisos[permiso_normalizado],
            "fuente": "catalogo_permisos_verificado",
            "confianza": "muy_alta"
        }

    # No inferir la marca a partir del nombre del XML.
    # Si no existe una correspondencia verificada,
    # la estación queda pendiente de identificación.

    return {
        "marca": "No identificada",
        "fuente": "sin_coincidencia_verificada",
        "confianza": "ninguna"
    }


# ============================================================
# VALIDACION DE PRECIOS
# ============================================================

def precio_es_valido(tipo, valor):

    if tipo not in RANGOS_PRECIOS:
        return False

    minimo, maximo = RANGOS_PRECIOS[tipo]

    return minimo <= valor <= maximo


def fecha_reporte_valida(update_str, ahora):

    if not update_str:
        return True

    try:

        fecha = datetime.fromisoformat(
            update_str.strip().replace("Z", "+00:00")
        )

        if fecha.tzinfo is None:

            fecha = fecha.replace(
                tzinfo=timezone.utc
            )

        antiguedad = (
            ahora - fecha
        ).total_seconds() / 86400

        return (
            0 <= antiguedad <= DIAS_MAXIMOS_INACTIVA
        )

    except (ValueError, TypeError):

        return False


# ============================================================
# PROCESAMIENTO PRINCIPAL
# ============================================================

def procesar():

    print("=" * 55)
    print("INICIANDO ACTUALIZACION DE GASOLINERAS")
    print("=" * 55)

    # 1. Descargar XML oficiales.

    xml_places = descargar_xml(URLS_PLACES)

    xml_prices = descargar_xml(URLS_PRICES)

    # 2. Cargar equivalencias de marcas.

    mapa_marcas = cargar_mapa_permisos_marcas()

    # 3. Leer XML.

    root_places = ET.fromstring(xml_places)

    root_prices = ET.fromstring(xml_prices)

    ahora = datetime.now(timezone.utc)

    # ========================================================
    # PROCESAR PRECIOS
    # ========================================================

    precios_dict = {}

    for place in obtener_places(root_prices):

        place_id = obtener_atributo(
            place,
            "place_id"
        )

        if not place_id:
            continue

        precios = {}

        for gas in obtener_hijos(place, "gas_price"):

            tipo = obtener_atributo(
                gas,
                "type"
            ).lower().strip()

            try:

                valor = float(gas.text)

            except (ValueError, TypeError):

                continue

            if not precio_es_valido(tipo, valor):
                continue

            update_str = obtener_atributo(
                gas,
                "update_time"
            )

            if not fecha_reporte_valida(
                update_str,
                ahora
            ):

                continue

            precios[tipo] = round(valor, 2)

        if precios:

            precios_dict[place_id] = precios

    print(
        f"Estaciones con precios válidos: {len(precios_dict)}"
    )

    # ========================================================
    # PROCESAR ESTACIONES
    # ========================================================

    estaciones_finales = []

    estadisticas = {
        "catalogo_permisos": 0,
        "nombre_estacion": 0,
        "sin_identificar": 0
    }

    for place in obtener_places(root_places):
        
        place_id = obtener_atributo(
            place,
            "place_id"
        )

        if not place_id:
            continue

        if place_id not in precios_dict:
            continue

        nombre = obtener_texto(
            place,
            "name"
        )

        permiso = obtener_texto(
            place,
            "cre_id"
        )

        loc_elem = obtener_hijo(
            place,
            "location"
        )

        if not nombre or loc_elem is None:
            continue

        # Obtener coordenadas.

        x_elem = obtener_hijo(
            loc_elem,
            "x"
        )

        y_elem = obtener_hijo(
            loc_elem,
            "y"
        )

        if x_elem is None or y_elem is None:
            continue

        try:

            lng = float(x_elem.text)

            lat = float(y_elem.text)

            # Limites geograficos aproximados de Mexico.

            if not (
                14.0 <= lat <= 33.0
                and -118.5 <= lng <= -86.0
            ):

                continue

        except (ValueError, TypeError):

            continue

        nombre = " ".join(nombre.split())

        permiso = permiso.strip()

        # Identificar marca.

        resultado_marca = identificar_marca(
            nombre,
            permiso,
            mapa_marcas
        )

        marca = resultado_marca["marca"]

        fuente = resultado_marca["fuente"]

        confianza = resultado_marca["confianza"]

        # Estadisticas.

        if fuente == "catalogo_permisos_verificado":

            estadisticas["catalogo_permisos"] += 1

        else:

            estadisticas["sin_identificar"] += 1

        # Guardar estacion.

        estaciones_finales.append({

            "id": place_id,

            "permiso": permiso,

            "nombre": nombre,

            "marca": marca,

            "marca_fuente": fuente,

            "marca_confianza": confianza,

            "lat": round(lat, 6),

            "lng": round(lng, 6),

            "precios": precios_dict[place_id]

        })

    # Consultar DENUE de forma limitada.
    # Los candidatos quedan pendientes de revisión manual.

    token_inegi = os.getenv("INEGI_API_TOKEN", "").strip()

    actualizar_cache_denue(
        estaciones_finales,
        token_inegi,
        "denue_cache.json"
    )
    
    # ========================================================
    # ESTADISTICAS FINALES
    # ========================================================

    total = len(estaciones_finales)

    identificadas = (
        estadisticas["catalogo_permisos"]
    )

    porcentaje = (
        round(identificadas / total * 100, 2)
        if total else 0
    )

    salida = {

        "actualizado_utc": ahora.strftime(
            "%Y-%m-%d %H:%M:%S"
        ),

        "total_activas": total,

        "estadisticas_marcas": {

            "identificadas_por_permiso":
                estadisticas["catalogo_permisos"],

            "identificadas_por_nombre":
                estadisticas["nombre_estacion"],

            "sin_identificar":
                estadisticas["sin_identificar"],

            "total_identificadas":
                identificadas,

            "porcentaje_identificado":
                porcentaje

        },

        "estaciones": estaciones_finales

    }

    # ========================================================
    # GUARDAR JSON
    # ========================================================

    with open(
        ARCHIVO_SALIDA,
        "w",
        encoding="utf-8"
    ) as archivo:

        json.dump(
            salida,
            archivo,
            ensure_ascii=False,
            separators=(",", ":")
        )

    # ========================================================
    # MOSTRAR RESULTADOS
    # ========================================================

    print("\n" + "=" * 55)

    print("ACTUALIZACION COMPLETADA")

    print("=" * 55)

    print(f"Total de estaciones: {total}")

    print(
        "Identificadas por permiso: "
        f"{estadisticas['catalogo_permisos']}"
    )

    print(
        "Identificadas por nombre (desactivado): "
        f"{estadisticas['nombre_estacion']}"
    )

    print(
        "Sin identificar: "
        f"{estadisticas['sin_identificar']}"
    )

    print(
        f"Porcentaje identificado: {porcentaje}%"
    )

    print(f"Archivo generado: {ARCHIVO_SALIDA}")

    print("=" * 55)


# ============================================================
# EJECUCION
# ============================================================

if __name__ == "__main__":

    try:

        procesar()

    except Exception as error:

        print("\nERROR DURANTE EL PROCESAMIENTO:")

        print(str(error))

        raise
