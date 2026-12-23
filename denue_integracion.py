"""Consulta conservadora de DENUE para generar candidatos CNE-DENUE.

No asigna marcas comerciales automáticamente. Las asociaciones nuevas quedan
pendientes de revisión humana en denue_cache.json.
"""

import json
import math
import os
import ssl
import urllib.parse
import urllib.request
from datetime import datetime, timezone

ARCHIVO_CACHE = "denue_cache.json"
RADIO_METROS = 1000
MAX_CONSULTAS_POR_DIA = 10
REINTENTO_ERROR_HORAS = 24
RECONSULTA_DIAS = 30
MAX_CANDIDATOS_GUARDADOS = 15
URL_BASE = "https://www.inegi.org.mx/app/api/denue/v1/consulta/Buscar"


def ahora_utc():
    return datetime.now(timezone.utc)


def fecha_iso(fecha=None):
    return (fecha or ahora_utc()).replace(microsecond=0).isoformat()


def cargar_cache(ruta=ARCHIVO_CACHE):
    if not os.path.exists(ruta):
        return {"version": 2, "actualizado_utc": None, "por_permiso": {},
                "consultas_por_place_id": {}, "ultimo_lote_fecha_utc": None}
    try:
        with open(ruta, "r", encoding="utf-8") as f:
            cache = json.load(f)
        if not isinstance(cache, dict):
            raise ValueError("La raíz de la caché no es un objeto JSON")
        cache.setdefault("version", 2)
        cache.setdefault("por_permiso", {})
        cache.setdefault("consultas_por_place_id", {})
        cache.setdefault("ultimo_lote_fecha_utc", None)
        return cache
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        # No sobrescribir silenciosamente una caché ilegible.
        raise RuntimeError(f"No se pudo leer {ruta}: {exc}") from exc


def guardar_cache(cache, ruta=ARCHIVO_CACHE):
    cache["version"] = 2
    cache["actualizado_utc"] = fecha_iso()
    temporal = ruta + ".tmp"
    with open(temporal, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(temporal, ruta)


def distancia_metros(lat1, lon1, lat2, lon2):
    radio_tierra = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * radio_tierra * math.asin(math.sqrt(a))


def es_establecimiento_gasolinero(registro):
    actividad = str(registro.get("Clase_actividad", "")).upper()
    nombre = str(registro.get("Nombre", "")).upper()
    return any(p in actividad for p in ("GASOLINA", "DIESEL", "ESTACIONES DE SERVICIO")) or \
        any(p in nombre for p in ("GASOLINERA", "GASOLINERIA", "ESTACION DE SERVICIO"))



def consultar_denue(lat, lng, token):
    coordenadas = f"{lat:.8f},{lng:.8f}"

    url = (
        f"{URL_BASE}/todos/"
        f"{urllib.parse.quote(coordenadas, safe=',')}/"
        f"{RADIO_METROS}/"
        f"{urllib.parse.quote(token, safe='')}"
    )

    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Precios-Gasolina-Mexico/1.0",
            "Accept": "application/json"
        }
    )

    contexto = ssl.create_default_context()

    with urllib.request.urlopen(
        req,
        timeout=45,
        context=contexto
    ) as respuesta:

        codigo_http = respuesta.status
        tipo_contenido = respuesta.headers.get(
            "Content-Type", "No especificado"
        )

        datos = respuesta.read().decode("utf-8-sig")

    if not datos.strip():
        return []

    try:
        resultado = json.loads(datos)

    except json.JSONDecodeError as exc:
        muestra = datos[:500].replace(token, "[TOKEN OCULTO]")

        raise ValueError(
            f"Respuesta no JSON. HTTP {codigo_http}. "
            f"Content-Type: {tipo_contenido}. "
            f"Contenido: {muestra}"
        ) from exc

    # DENUE puede devolver el JSON dentro de una cadena.
    # Si sucede, decodificar por segunda vez.
    if isinstance(resultado, str):
        try:
            resultado = json.loads(resultado)

        except json.JSONDecodeError as exc:
            muestra = resultado[:500].replace(
                token, "[TOKEN OCULTO]"
            )

            raise ValueError(
                "DENUE devolvió una cadena que contiene "
                f"JSON inválido: {muestra}"
            ) from exc

    if not isinstance(resultado, list):

        muestra = json.dumps(
            resultado,
            ensure_ascii=False
        )[:500].replace(token, "[TOKEN OCULTO]")

        raise ValueError(
            f"Respuesta JSON inesperada. "
            f"HTTP: {codigo_http}. "
            f"Content-Type: {tipo_contenido}. "
            f"Tipo: {type(resultado).__name__}. "
            f"Contenido: {muestra}"
        )

    return resultado

def candidatos_gasolinera(registros, lat, lng):
    candidatos = []
    vistos = set()
    for r in registros:
        if not isinstance(r, dict) or not es_establecimiento_gasolinero(r):
            continue
        denue_id = str(r.get("Id", "")).strip()
        if not denue_id or denue_id in vistos:
            continue
        try:
            dlat = float(r.get("Latitud"))
            dlng = float(r.get("Longitud"))
        except (TypeError, ValueError):
            continue
        distancia = distancia_metros(lat, lng, dlat, dlng)
        vistos.add(denue_id)
        candidatos.append({
            "denue_id": denue_id,
            "nombre": str(r.get("Nombre", "")),
            "razon_social": str(r.get("Razon_social", "")),
            "clase_actividad": str(r.get("Clase_actividad", "")),
            "lat": dlat,
            "lng": dlng,
            "distancia_m": round(distancia, 2),
            "ubicacion": str(r.get("Ubicacion", "")),
        })
    candidatos.sort(key=lambda x: x["distancia_m"])
    return candidatos[:MAX_CANDIDATOS_GUARDADOS]


def _fecha_desde(valor):
    if not valor:
        return None
    try:
        return datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
    except ValueError:
        return None


def _debe_reconsultar(registro, ahora):
    if not isinstance(registro, dict):
        return True
    fecha = _fecha_desde(registro.get("consultado_utc"))
    if fecha is None:
        return True
    if registro.get("estado") == "error":
        return (ahora - fecha).total_seconds() >= REINTENTO_ERROR_HORAS * 3600
    return (ahora - fecha).total_seconds() >= RECONSULTA_DIAS * 86400


def actualizar_cache_denue(estaciones, token, ruta=ARCHIVO_CACHE):
    """Consulta un lote diario de estaciones sin vínculo DENUE verificado.

    Devuelve un resumen; no modifica la marca ni el JSON público de estaciones.
    """
    if not token:
        print("DENUE: no se recibió INEGI_API_TOKEN; se omiten consultas.")
        return {"consultadas": 0, "pendientes": 0}

    cache = cargar_cache(ruta)
    consultas = cache["consultas_por_place_id"]
    por_permiso = cache["por_permiso"]
    ahora = ahora_utc()
    hoy = ahora.date().isoformat()

    # Seleccionar solo estaciones sin asociación CNE-DENUE ya verificada y
    # sin una consulta reciente para su place_id CNE.
    pendientes = []
    for estacion in estaciones:
        permiso = str(estacion.get("permiso", "")).strip().upper()
        place_id = str(estacion.get("id", "")).strip()
        if not place_id or permiso in por_permiso:
            continue
        if _debe_reconsultar(consultas.get(place_id), ahora):
            pendientes.append(estacion)

    if cache.get("ultimo_lote_fecha_utc") == hoy:
        print("DENUE: el lote diario ya se ejecutó; no se harán más consultas hoy.")
        return {"consultadas": 0, "pendientes": len(pendientes)}

    lote = pendientes[:MAX_CONSULTAS_POR_DIA]
    if not lote:
        print("DENUE: no hay estaciones nuevas que consultar.")
        cache["ultimo_lote_fecha_utc"] = hoy
        guardar_cache(cache, ruta)
        return {"consultadas": 0, "pendientes": 0}

    consultadas = 0
    for estacion in lote:
        place_id = str(estacion.get("id", "")).strip()
        permiso = str(estacion.get("permiso", "")).strip()
        try:
            lat = float(estacion["lat"])
            lng = float(estacion["lng"])
            registros = consultar_denue(lat, lng, token)
            candidatos = candidatos_gasolinera(registros, lat, lng)
            consultas[place_id] = {
                "permiso_cne": permiso,
                "consultado_utc": fecha_iso(ahora),
                "radio_m": RADIO_METROS,
                "estado": "candidatos" if candidatos else "sin_candidatos_gasolinera",
                "candidatos": candidatos,
                "revision": "pendiente_manual",
                "nota": "Los candidatos no constituyen una identificación ni autorizan asignar una marca.",
            }
            consultadas += 1
            print(f"DENUE: consulta completada para place_id CNE {place_id}; candidatos: {len(candidatos)}")
        except Exception as exc:
            consultas[place_id] = {
                "permiso_cne": permiso,
                "consultado_utc": fecha_iso(ahora),
                "estado": "error",
                "error": str(exc)[:300],
                "revision": "reintentar",
            }
            print(f"DENUE: error consultando place_id CNE {place_id}: {exc}")

    cache["ultimo_lote_fecha_utc"] = hoy
    guardar_cache(cache, ruta)
    print(f"DENUE: {consultadas} consultas realizadas; {max(0, len(pendientes)-len(lote))} estaciones quedan en cola.")
    return {"consultadas": consultadas, "pendientes": max(0, len(pendientes)-len(lote))}
