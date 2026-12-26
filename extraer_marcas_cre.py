import csv
import json
import re
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path

ARCHIVO_XML = Path("20201201-cre-permisos-marcas-distintas-a-pemex.xml")
ARCHIVO_GASOLINERAS = Path("gasolineras.json")
ARCHIVO_MANUAL = Path("permisos_marcas.csv")

SALIDA_CSV = Path("marcas_cre_historicas.csv")
SALIDA_JSON = Path("informe_marcas_cre.json")

NS = {
    "ss": "urn:schemas-microsoft-com:office:spreadsheet"
}

PATRON_PERMISO = re.compile(
    r"^PL/\d+/EXP/ES/\d{4}$",
    re.IGNORECASE
)

COLUMNAS = [
    "Permiso",
    "Razón social",
    "Dirección",
    "Colonia",
    "Código Postal",
    "Municipio",
    "Entidad Federativa",
    "Franquicia/Marca",
    "Tipo de estación",
]


def leer_xml():
    arbol = ET.parse(ARCHIVO_XML)
    raiz = arbol.getroot()

    registros = []
    encabezados_detectados = 0
    filas_sin_permiso = 0
    filas_invalidas = 0

    for fila in raiz.findall(".//ss:Worksheet/ss:Table/ss:Row", NS):
        valores = [""] * 9
        siguiente_columna = 1

        for celda in fila.findall("ss:Cell", NS):
            indice = celda.get(f"{{{NS['ss']}}}Index")

            if indice:
                siguiente_columna = int(indice)

            dato = celda.find("ss:Data", NS)
            texto = ""

            if dato is not None:
                texto = "".join(dato.itertext()).strip()

            if 1 <= siguiente_columna <= 9:
                valores[siguiente_columna - 1] = texto

            siguiente_columna += 1

        if not any(valores):
            continue

        primer_valor = valores[0].strip().casefold()

        if primer_valor == "permiso":
            encabezados_detectados += 1
            continue

        permiso = valores[0].strip()

        if not permiso:
            filas_sin_permiso += 1
            continue

        if not PATRON_PERMISO.fullmatch(permiso):
            filas_invalidas += 1
            continue

        registros.append(dict(zip(COLUMNAS, valores)))

    if not registros:
        raise RuntimeError(
            "No se encontraron registros con permisos CNE válidos."
        )

    return registros, {
        "encabezados_detectados": encabezados_detectados,
        "filas_sin_permiso": filas_sin_permiso,
        "filas_invalidas": filas_invalidas,
    }


def permisos_actuales():
    with ARCHIVO_GASOLINERAS.open(
        "r", encoding="utf-8-sig"
    ) as archivo:
        datos = json.load(archivo)

    encontrados = set()

    def recorrer(elemento):
        if isinstance(elemento, dict):
            for valor in elemento.values():
                recorrer(valor)

        elif isinstance(elemento, list):
            for valor in elemento:
                recorrer(valor)

        elif isinstance(elemento, str):
            valor = elemento.strip()
            if PATRON_PERMISO.fullmatch(valor):
                encontrados.add(valor.upper())

    recorrer(datos)
    return encontrados


def marcas_verificadas():
    resultado = {}

    if not ARCHIVO_MANUAL.exists():
        return resultado

    with ARCHIVO_MANUAL.open(
        "r", encoding="utf-8-sig", newline=""
    ) as archivo:
        lector = csv.DictReader(archivo)

        for fila in lector:
            permiso = (fila.get("permiso") or "").strip().upper()
            marca = (fila.get("marca") or "").strip()

            if permiso and marca:
                resultado[permiso] = marca

    return resultado


def main():
    print("\n=== EXTRACCIÓN HISTÓRICA CRE ===\n")
    print("Fuente: XML CRE del 1 de diciembre de 2020")
    print("Costo: $0 MXN\n")

    registros, estadisticas_xml = leer_xml()
    actuales = permisos_actuales()
    manuales = marcas_verificadas()

    marcas_por_permiso = defaultdict(set)
    filas_por_permiso = defaultdict(list)

    for registro in registros:
        permiso = registro["Permiso"].strip().upper()
        marca = registro["Franquicia/Marca"].strip()

        marcas_por_permiso[permiso].add(marca)
        filas_por_permiso[permiso].append(registro)

    permisos_xml = set(marcas_por_permiso)

    permisos_con_conflicto = {
        permiso
        for permiso, marcas in marcas_por_permiso.items()
        if len(marcas) > 1
    }

    permisos_en_actuales = permisos_xml & actuales
    permisos_sin_actual = permisos_xml - actuales

    coincidencias_manual = 0
    diferencias_manual = 0
    sin_registro_manual = 0

    conteo_marcas = Counter()
    permisos_por_marca = defaultdict(set)

    for registro in registros:
        permiso = registro["Permiso"].strip().upper()
        marca = registro["Franquicia/Marca"].strip()

        conteo_marcas[marca] += 1
        permisos_por_marca[marca].add(permiso)

        if permiso not in manuales:
            sin_registro_manual += 1
        elif manuales[permiso].casefold() == marca.casefold():
            coincidencias_manual += 1
        else:
            diferencias_manual += 1

    campos_salida = COLUMNAS + [
        "Coincide_con_gasolineras_actuales",
        "Marca_verificada_manual",
        "Estado_comparacion",
        "Conflicto_en_XML",
    ]

    with SALIDA_CSV.open(
        "w", encoding="utf-8-sig", newline=""
    ) as archivo:
        escritor = csv.DictWriter(
            archivo,
            fieldnames=campos_salida
        )
        escritor.writeheader()

        for registro in registros:
            permiso = registro["Permiso"].strip().upper()
            marca = registro["Franquicia/Marca"].strip()

            marca_manual = manuales.get(permiso, "")
            conflicto = permiso in permisos_con_conflicto

            if conflicto:
                estado = "conflicto_en_fuente_XML"
            elif not marca_manual:
                estado = "sin_registro_manual"
            elif marca_manual.casefold() == marca.casefold():
                estado = "coincidencia_textual"
            else:
                estado = "diferencia_textual"

            fila = dict(registro)
            fila.update({
                "Coincide_con_gasolineras_actuales":
                    "SI" if permiso in actuales else "NO",
                "Marca_verificada_manual": marca_manual,
                "Estado_comparacion": estado,
                "Conflicto_en_XML":
                    "SI" if conflicto else "NO",
            })

            escritor.writerow(fila)

    marcas_resumen = []

    for marca, permisos in sorted(
        permisos_por_marca.items(),
        key=lambda elemento: elemento[0].casefold()
    ):
        marcas_resumen.append({
            "marca_original": marca,
            "registros": conteo_marcas[marca],
            "permisos_unicos": len(permisos),
            "permisos_en_gasolineras_actuales":
                len(permisos & actuales),
        })

    informe = {
        "fuente": ARCHIVO_XML.name,
        "fecha_referencia": "2020-12-01",
        "asignacion_automatica": False,
        "estadisticas_xml": estadisticas_xml,
        "registros_validos": len(registros),
        "permisos_unicos_xml": len(permisos_xml),
        "marcas_distintas_originales":
            len(permisos_por_marca),
        "registros_duplicados":
            len(registros) - len(permisos_xml),
        "permisos_con_varias_marcas_en_xml":
            len(permisos_con_conflicto),
        "permisos_en_gasolineras_actuales":
            len(permisos_en_actuales),
        "permisos_que_no_aparecen_en_gasolineras_actuales":
            len(permisos_sin_actual),
        "permisos_manuales_comparados": len(manuales),
        "coincidencias_textuales_con_manual":
            coincidencias_manual,
        "diferencias_textuales_con_manual":
            diferencias_manual,
        "registros_sin_asociacion_manual":
            sin_registro_manual,
        "marcas": marcas_resumen,
    }

    with SALIDA_JSON.open(
        "w", encoding="utf-8"
    ) as archivo:
        json.dump(
            informe,
            archivo,
            ensure_ascii=False,
            indent=2
        )

    print("=== RESULTADOS ===")
    print(f"Registros válidos: {len(registros)}")
    print(f"Permisos únicos: {len(permisos_xml)}")
    print(f"Marcas distintas: {len(permisas_por_marca)}")
    print(
        "Registros duplicados: "
        f"{len(registros) - len(permisos_xml)}"
    )
    print(
        "Permisos con varias marcas en XML: "
        f"{len(permisos_con_conflicto)}"
    )
    print(
        "Permisos coincidentes con gasolineras.json: "
        f"{len(permisos_en_actuales)}"
    )
    print(
        "Permisos no encontrados en gasolineras.json: "
        f"{len(permisos_sin_actual)}"
    )
    print(
        "Coincidencias textuales con catálogo manual: "
        f"{coincidencias_manual}"
    )
    print(
        "Diferencias textuales con catálogo manual: "
        f"{diferencias_manual}"
    )
    print("\nArchivos generados:")
    print(f"- {SALIDA_CSV}")
    print(f"- {SALIDA_JSON}")
    print("\nNo se modificó ningún archivo del proyecto.")


if __name__ == "__main__":
    main()
