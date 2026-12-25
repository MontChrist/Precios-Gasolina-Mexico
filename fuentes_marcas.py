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
    """Extrae tablas y conserva el encabezado de su sección."""
    ETIQUETAS_CONTEXTO = {
        "h1", "h2", "h3", "h4", "h5", "h6",
        "p", "strong", "b",
    }

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tablas = []
        self.tabla_actual = None
        self.fila_actual = None
        self.celda_actual = None
        self.contexto_actual = ""
        self.etiqueta_contexto = None
        self.texto_contexto = []

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()

        if tag == "table":
            self.tabla_actual = []

        elif tag == "tr" and self.tabla_actual is not None:
            self.fila_actual = []

        elif tag in ("td", "th") and self.fila_actual is not None:
            self.celda_actual = []

        elif tag in self.ETIQUETAS_CONTEXTO and self.tabla_actual is None:
            self.etiqueta_contexto = tag
            self.texto_contexto = []

        elif tag == "br" and self.celda_actual is not None:
            self.celda_actual.append(" ")

    def handle_data(self, data):
        if self.celda_actual is not None:
            self.celda_actual.append(data)

        if self.etiqueta_contexto is not None:
            self.texto_contexto.append(data)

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
                self.tablas.append({
                    "seccion": self.contexto_actual,
                    "filas": self.tabla_actual,
                })
            self.tabla_actual = None

        elif tag == self.etiqueta_contexto:
            texto = " ".join("".join(self.texto_contexto).split())
            if texto:
                self.contexto_actual = texto
            self.etiqueta_contexto = None
            self.texto_contexto = []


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


def clasificar_seccion_g500(texto):
    """Clasifica únicamente cuando el encabezado es reconocible."""
    encabezado = normalizar_encabezado(texto)

    if "FACTURAN SOLO EN EFECTIVO" in encabezado:
        return "facturacion_efectivo"

    if "ESTACIONES QUE FACTURAN EN MI APP" in encabezado:
        return "facturacion_app"

    if "ESTACIONES CON EL PROGRAMA ESCUDERIA" in encabezado:
        return "escuderia"

    return "seccion_no_identificada"


def extraer_registros_g500(html, url, fuente=None):
    """
    Extrae permisos CNE y conserva la sección y procedencia.
    No deduce marcas a partir de razones sociales.
    """
    fuente = fuente or {}

    lector = LectorTablasHTML()
    lector.feed(html)

    registros = []

    for tabla_info in lector.tablas:
        tabla = tabla_info["filas"]
        seccion_texto = tabla_info["seccion"]
        seccion = clasificar_seccion_g500(seccion_texto)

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
                    "estado": buscar_indice(normalizados, {"ESTADO"}),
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

            tipo_evidencia = (
                seccion
                if seccion != "seccion_no_identificada"
                else fuente.get("tipo", "tipo_no_identificado")
            )

            registros.append({
                "permiso": permiso,
                "razon_social_fuente": celda("razon_social"),
                "estado_fuente": celda("estado"),
                "nombre_estacion_fuente": celda("nombre_estacion"),
                "domicilio_fuente": celda("domicilio"),
                "nombre_fuente": fuente.get("nombre", ""),
                "tipo_evidencia": tipo_evidencia,
                "seccion_fuente": seccion_texto,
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
                "tipo_evidencia": registro.get(
                    "tipo_evidencia",
                    "tipo_no_identificado",
                ),
                "nombre_fuente": registro.get("nombre_fuente", ""),
                "seccion_fuente": registro.get("seccion_fuente", ""),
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


def consolidar_por_permiso(registros, coincidencias):
    """Genera un expediente por permiso, conservando todas las evidencias."""
    registros_por_permiso = {}
    coincidencias_por_permiso = {}

    for registro in registros:
        permiso = registro["permiso"]
        registros_por_permiso.setdefault(permiso, []).append(registro)

    for coincidencia in coincidencias:
        permiso = coincidencia["permiso"]
        coincidencias_por_permiso.setdefault(
            permiso, []
        ).append(coincidencia)

    expedientes = []

    permisos = sorted(
        set(registros_por_permiso) |
        set(coincidencias_por_permiso)
    )

    for permiso in permisos:
        evidencias = registros_por_permiso.get(permiso, [])
        estaciones = coincidencias_por_permiso.get(permiso, [])

        estados = {
            x["estado_revision"] for x in estaciones
        }

        if "conflicto_con_catalogo_verificado" in estados:
            estado = "conflicto_con_catalogo_verificado"
        elif "coincide_catalogo_verificado" in estados:
            estado = "coincide_catalogo_verificado"
        elif estaciones:
            estado = "pendiente_verificacion_manual"
        else:
            estado = "sin_coincidencia_en_proyecto"

        expedientes.append({
            "permiso": permiso,
            "marca_candidata": "G500",
            "estado_revision": estado,
            "marca_catalogo_verificado": (
                estaciones[0]["marca_catalogo_verificado"]
                if estaciones else None
            ),
            "ids_estaciones_proyecto": sorted({
                x["id_estacion"] for x in estaciones
                if x["id_estacion"]
            }),
            "evidencias": evidencias,
            "numero_evidencias": len(evidencias),
            "tipos_evidencia": sorted({
                x.get("tipo_evidencia", "")
                for x in evidencias
            }),
            "no_asignar_automaticamente": True,
            "vigencia_actual_confirmada": False,
        })

    return expedientes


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
            registros = extraer_registros_g500(
                html,
                fuente["url"],
                fuente,
            )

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
            registro.get("tipo_evidencia", ""),
            registro.get("seccion_fuente", ""),
            registro["razon_social_fuente"],
            registro["domicilio_fuente"],
        )
        if clave not in claves:
            claves.add(clave)
            registros_unicos.append(registro)

    expedientes = consolidar_por_permiso(
        registros_unicos,
        coincidencias,
    )

    permisos_con_coincidencia = {
        x["permiso"] for x in coincidencias
    }

    permisos_pendientes = {
        x["permiso"] for x in coincidencias
        if x["estado_revision"] == "pendiente_verificacion_manual"
    }

    permisos_conflicto = {
        x["permiso"] for x in coincidencias
        if x["estado_revision"] == "conflicto_con_catalogo_verificado"
    }

    permisos_g500_verificados = {
        x["permiso"] for x in coincidencias
        if x["estado_revision"] == "coincide_catalogo_verificado"
    }

    permisos_con_varias_secciones = {
        x["permiso"] for x in expedientes
        if len(x["tipos_evidencia"]) > 1
    }
  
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
            "registros_fuente_sin_deduplicar": len(registros_fuente),
            "registros_fuente_deduplicados": len(registros_unicos),
            "permisos_unicos_extraidos_g500": len({
                x["permiso"] for x in registros_unicos
            }),
            "permisos_unicos_con_coincidencia": len(
                permisos_con_coincidencia
            ),
            "permisos_unicos_pendientes_revision": len(
                permisos_pendientes
            ),
            "permisos_unicos_con_conflicto": len(
                permisos_conflicto
            ),
            "permisos_g500_ya_verificados": len(
                permisos_g500_verificados
            ),
            "permisos_con_varias_secciones": len(
                permisos_con_varias_secciones
            ),
        },
        "fuentes_consultadas": estado_fuentes,
        "fuente_petro7_pendiente": FUENTE_PETRO7,
        "coincidencias_por_permiso": coincidencias,
        "expedientes_por_permiso": expedientes,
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
        "Permisos únicos con coincidencia exacta: "
        f"{reporte['resumen']['permisos_unicos_con_coincidencia']}"
    )
    print(
        "Permisos únicos pendientes de revisión manual: "
        f"{reporte['resumen']['permisos_unicos_pendientes_revision']}"
    )
    print(
        "Permisos únicos con conflicto: "
        f"{reporte['resumen']['permisos_unicos_con_conflicto']}"
    )
    print(f"Archivo generado: {ARCHIVO_SALIDA}")
    print(
        "\nIMPORTANTE: ninguna coincidencia se asignó como marca."
    )


if __name__ == "__main__":
    main()
