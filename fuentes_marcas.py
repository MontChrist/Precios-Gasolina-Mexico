#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Prueba independiente de fuentes públicas para identificar marcas.
No modifica actualizar_precios.py, permisos_marcas.csv ni gasolineras.json.

IMPORTANTE:
- Solo cruza permisos CNE exactos.
- Las listas G500 incluidas son de promociones/programas; no prueban
  por sí solas que la estación conserve actualmente esa imagen comercial.
- Nunca asigna marcas automáticamente.
"""

import csv
import json
import re
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path


ARCHIVO_ESTACIONES = Path("gasolineras.json")
ARCHIVO_MARCAS = Path("permisos_marcas.csv")
ARCHIVO_SALIDA = Path("fuentes_marcas_candidatas.json")


FUENTES_G500 = [
    {
        "nombre": "G500 - Rífatela con Mi App G500, Anexo 1",
        "url": "https://g500network.com/rifatelaconmiappg500-anexo1/",
        "tipo": "promocion_o_programa",
    },
    {
        "nombre": "G500 - G5 Refrigerante",
        "url": "https://g500network.com/g5-refrigerante/",
        "tipo": "promocion_o_programa",
    },
    {
        "nombre": "G500 - Termos G500",
        "url": "https://g500network.com/termosg500/",
        "tipo": "promocion_o_programa",
    },
    {
        "nombre": "G500 - Mi App G500: facturacion y Escuderia",
        "url": "https://g500network.com/mi-app-g500-terminos-y-condiciones/",
        "tipo": "programa_app_y_listados_de_estaciones",
    },
]

FUENTE_PETRO7 = {
    "nombre": "Petro Seven - Directorio oficial",
    "url": "https://petro-7.com.mx/estaciones/",
    "estado": "pendiente_de_cruce_por_permiso",
    "motivo": (
        "El directorio publica nombres y domicilios, pero no se ha "
        "identificado un permiso CNE en cada registro. El JSON del "
        "proyecto contiene coordenadas, no domicilios normalizados. "
        "No se utilizará proximidad ni geocodificación para asignar "
        "marcas automáticamente."
    ),
}


def normalizar_permiso(valor):
    """Normaliza espacios y valida el formato de un permiso CNE."""
    if not valor:
        return ""

    permiso = re.sub(r"\s+", "", str(valor)).upper()

    if re.fullmatch(r"PL/\d+/EXP/ES/\d{4}", permiso):
        return permiso

    return ""


def normalizar_encabezado(valor):
    valor = str(valor or "").strip().upper()
    reemplazos = {
        "Á": "A", "É": "E", "Í": "I",
        "Ó": "O", "Ú": "U", "Ü": "U",
    }
    for origen, destino in reemplazos.items():
        valor = valor.replace(origen, destino)
    return re.sub(r"\s+", " ", valor)


class LectorTablasHTML(HTMLParser):
    """Extrae filas de tablas HTML sin dependencias externas."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tablas = []
        self.tabla_actual = None
        self.fila_actual = None
        self.celda_actual = None

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()

        if tag == "table":
            self.tabla_actual = []

        elif tag == "tr" and self.tabla_actual is not None:
            self.fila_actual = []

        elif tag in ("td", "th") and self.fila_actual is not None:
            self.celda_actual = []

        elif tag == "br" and self.celda_actual is not None:
            self.celda_actual.append(" ")

    def handle_data(self, data):
        if self.celda_actual is not None:
            self.celda_actual.append(data)

    def handle_endtag(self, tag):
        tag = tag.lower()

        if tag in ("td", "th") and self.celda_actual is not None:
            texto = " ".join("".join(self.celda_actual).split())
            self.fila_actual.append(texto)
            self.celda_actual = None

        elif tag == "tr" and self.fila_actual is not None:
            if any(celda.strip() for celda in self.fila_actual):
                self.tabla_actual.append(self.fila_actual)
            self.fila_actual = None

        elif tag == "table" and self.tabla_actual is not None:
            if self.tabla_actual:
                self.tablas.append(self.tabla_actual)
            self.tabla_actual = None


def descargar_html(url):
    solicitud = urllib.request.Request(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (compatible; "
                "Precios-Gasolina-Mexico/1.0)"
            ),
            "Accept": "text/html,application/xhtml+xml",
        },
    )

    with urllib.request.urlopen(solicitud, timeout=45) as respuesta:
        contenido = respuesta.read()

    # Los sitios consultados normalmente entregan UTF-8.
    return contenido.decode("utf-8", errors="replace")


def buscar_indice(encabezados, alternativas):
    for indice, encabezado in enumerate(encabezados):
        texto = normalizar_encabezado(encabezado)
        if texto in alternativas:
            return indice
    return None


def extraer_registros_g500(html, url):
    """
    Extrae filas con permiso exacto de las tablas G500.
    Acepta encabezados 'PERMISO CRE', 'CRE' o 'PERMISO'.
    """
    lector = LectorTablasHTML()
    lector.feed(html)

    registros = []

    for tabla in lector.tablas:
        encabezados = None
        indices = None

        for numero_fila, fila in enumerate(tabla):
            normalizados = [normalizar_encabezado(x) for x in fila]

            indice_permiso = buscar_indice(
                normalizados,
                {"PERMISO CRE", "CRE", "PERMISO"},
            )

            if indice_permiso is not None:
                encabezados = normalizados
                indices = {
                    "permiso": indice_permiso,
                    "razon_social": buscar_indice(
                        normalizados,
                        {"RAZON SOCIAL", "RAZON SOCIAL DEL PERMISIONARIO"},
                    ),
                    "estado": buscar_indice(
                        normalizados,
                        {"ESTADO"},
                    ),
                    "nombre_estacion": buscar_indice(
                        normalizados,
                        {"NOMBRE DE LA ESTACION", "ESTACION"},
                    ),
                    "domicilio": buscar_indice(
                        normalizados,
                        {"DOMICILIO", "DIRECCION"},
                    ),
                }
                filas_datos = tabla[numero_fila + 1:]
                break
        else:
            continue

        for fila in filas_datos:
            if indices["permiso"] >= len(fila):
                continue

            permiso = normalizar_permiso(
                fila[indices["permiso"]]
            )
            if not permiso:
                continue

            def celda(nombre):
                indice = indices.get(nombre)
                if indice is None or indice >= len(fila):
                    return ""
                return " ".join(str(fila[indice]).split())

            registros.append({
                "permiso": permiso,
                "razon_social_fuente": celda("razon_social"),
                "estado_fuente": celda("estado"),
                "nombre_estacion_fuente": celda("nombre_estacion"),
                "domicilio_fuente": celda("domicilio"),
                "url_fuente": url,
            })

    return registros


def cargar_estaciones():
    with ARCHIVO_ESTACIONES.open("r", encoding="utf-8") as archivo:
        datos = json.load(archivo)

    estaciones = datos.get("estaciones", [])
    if not isinstance(estaciones, list):
        raise ValueError(
            "El campo 'estaciones' de gasolineras.json no es una lista."
        )

    return estaciones


def cargar_marcas_verificadas():
    mapa = {}

    if not ARCHIVO_MARCAS.exists():
        return mapa

    with ARCHIVO_MARCAS.open(
        "r", encoding="utf-8-sig", newline=""
    ) as archivo:
        lector = csv.DictReader(archivo)

        for fila in lector:
            permiso = normalizar_permiso(fila.get("permiso"))
            marca = (fila.get("marca") or "").strip()

            if permiso and marca:
                mapa[permiso] = marca

    return mapa


def cruzar_permisos(registros_fuente, estaciones, marcas_verificadas):
    """
    Cruza exclusivamente por permiso CNE exacto.
    Las asociaciones verificadas nunca se sustituyen.
    """
    estaciones_por_permiso = {}

    for estacion in estaciones:
        permiso = normalizar_permiso(estacion.get("permiso"))
        if permiso:
            estaciones_por_permiso.setdefault(permiso, []).append(estacion)

    coincidencias = []
    vistos = set()

    for registro in registros_fuente:
        permiso = normalizar_permiso(registro.get("permiso"))
        if not permiso:
            continue

        estaciones_coincidentes = estaciones_por_permiso.get(permiso, [])
        marca_verificada = marcas_verificadas.get(permiso)

        for estacion in estaciones_coincidentes:
            clave = (
                permiso,
                registro.get("url_fuente", ""),
                str(estacion.get("id", "")),
            )
            if clave in vistos:
                continue
            vistos.add(clave)

            if marca_verificada:
                if normalizar_encabezado(marca_verificada) == "G500":
                    estado = "coincide_catalogo_verificado"
                else:
                    estado = "conflicto_con_catalogo_verificado"
            else:
                estado = "pendiente_verificacion_manual"

            coincidencias.append({
                "permiso": permiso,
                "marca_candidata": "G500",
                "id_estacion": str(estacion.get("id", "")),
                "nombre_estacion_proyecto": estacion.get("nombre", ""),
                "marca_actual_proyecto": estacion.get(
                    "marca", "No identificada"
                ),
                "marca_catalogo_verificado": marca_verificada or None,
                "estado_revision": estado,
                "tipo_evidencia": "promocion_o_programa",
                "vigencia_actual_confirmada": False,
                "no_asignar_automaticamente": True,
                "razon_social_fuente": registro.get(
                    "razon_social_fuente", ""
                ),
                "estado_fuente": registro.get("estado_fuente", ""),
                "nombre_estacion_fuente": registro.get(
                    "nombre_estacion_fuente", ""
                ),
                "domicilio_fuente": registro.get("domicilio_fuente", ""),
                "url_fuente": registro.get("url_fuente", ""),
            })

    return coincidencias


def generar_reporte():
    estaciones = cargar_estaciones()
    marcas_verificadas = cargar_marcas_verificadas()

    registros_fuente = []
    estado_fuentes = []

    for fuente in FUENTES_G500:
        resultado = {
            "nombre": fuente["nombre"],
            "url": fuente["url"],
            "tipo": fuente["tipo"],
            "estado": "pendiente",
            "registros_extraidos": 0,
            "error": None,
        }

        try:
            html = descargar_html(fuente["url"])
            registros = extraer_registros_g500(html, fuente["url"])

            resultado["registros_extraidos"] = len(registros)
            resultado["estado"] = (
                "consultada" if registros else "sin_registros_detectados"
            )
            registros_fuente.extend(registros)

        except Exception as error:
            resultado["estado"] = "error"
            resultado["error"] = str(error)

        estado_fuentes.append(resultado)

    if not registros_fuente:
        raise RuntimeError(
            "No se extrajeron permisos de ninguna fuente G500. "
            "No se generará un archivo vacío; revisa los registros "
            "de error del workflow."
        )

    coincidencias = cruzar_permisos(
        registros_fuente,
        estaciones,
        marcas_verificadas,
    )

    # Eliminar filas repetidas de la fuente, conservando la primera.
    registros_unicos = []
    claves = set()

    for registro in registros_fuente:
        clave = (
            registro["permiso"],
            registro["url_fuente"],
            registro["razon_social_fuente"],
            registro["domicilio_fuente"],
        )
        if clave not in claves:
            claves.add(clave)
            registros_unicos.append(registro)

    return {
        "generado_utc": datetime.now(timezone.utc).isoformat(),
        "regla_costo": "0 MXN; solo páginas públicas y Python estándar",
        "advertencia": (
            "Este archivo contiene candidatos, no asignaciones. "
            "Las páginas G500 consultadas corresponden a promociones "
            "o programas y no demuestran por sí solas vigencia comercial "
            "actual. No modificar permisos_marcas.csv automáticamente."
        ),
        "resumen": {
            "estaciones_en_gasolineras_json": len(estaciones),
            "permisos_unicos_extraidos_g500": len({
                x["permiso"] for x in registros_unicos
            }),
            "registros_fuente": len(registros_unicos),
            "coincidencias_exactas_con_proyecto": len(coincidencias),
            "pendientes_revision_manual": sum(
                x["estado_revision"] == "pendiente_verificacion_manual"
                for x in coincidencias
            ),
            "conflictos_con_catalogo_verificado": sum(
                x["estado_revision"] == "conflicto_con_catalogo_verificado"
                for x in coincidencias
            ),
        },
        "fuentes_consultadas": estado_fuentes,
        "fuente_petro7_pendiente": FUENTE_PETRO7,
        "coincidencias_por_permiso": coincidencias,
        "registros_g500_extraidos": registros_unicos,
    }


def main():
    reporte = generar_reporte()

    with ARCHIVO_SALIDA.open("w", encoding="utf-8") as archivo:
        json.dump(
            reporte,
            archivo,
            ensure_ascii=False,
            indent=2,
        )

    print("\n=== ANALISIS DE FUENTES GRATUITAS ===")
    print("Costo: $0 MXN")
    print(
        "Permisos únicos extraídos de G500: "
        f"{reporte['resumen']['permisos_unicos_extraidos_g500']}"
    )
    print(
        "Coincidencias exactas con gasolineras.json: "
        f"{reporte['resumen']['coincidencias_exactas_con_proyecto']}"
    )
    print(
        "Pendientes de revisión manual: "
        f"{reporte['resumen']['pendientes_revision_manual']}"
    )
    print(
        "Conflictos con catálogo verificado: "
        f"{reporte['resumen']['conflictos_con_catalogo_verificado']}"
    )
    print(f"Archivo generado: {ARCHIVO_SALIDA}")
    print(
        "\nIMPORTANTE: ninguna coincidencia se asignó como marca."
    )


if __name__ == "__main__":
    main()
