
import csv
import json
from collections import defaultdict, Counter
from pathlib import Path


ARCHIVO_HISTORICO = Path(
    "resultados_cre/marcas_cre_historicas.csv"
)
ARCHIVO_GASOLINERAS = Path("gasolineras.json")
ARCHIVO_MANUAL = Path("permisos_marcas.csv")

SALIDA_CSV = Path(
    "resultados_cre/candidatos_marcas_cre.csv"
)
SALIDA_JSON = Path(
    "resultados_cre/informe_candidatos_cre.json"
)

FECHA_CRE = "2020-12-01"


def normalizar_permiso(valor):
    return (valor or "").strip().upper()


def cargar_historico():
    if not ARCHIVO_HISTORICO.exists():
        raise FileNotFoundError(
            f"No existe el archivo: {ARCHIVO_HISTORICO}"
        )

    por_permiso = defaultdict(list)

    with ARCHIVO_HISTORICO.open(
        "r", encoding="utf-8-sig", newline=""
    ) as archivo:
        lector = csv.DictReader(archivo)

        columnas = set(lector.fieldnames or [])
        requeridas = {
            "Permiso",
            "Franquicia/Marca",
            "Razón social",
            "Dirección",
            "Colonia",
            "Código Postal",
            "Municipio",
            "Entidad Federativa",
            "Tipo de estación",
        }

        faltantes = requeridas - columnas
        if faltantes:
            raise RuntimeError(
                "Faltan columnas en el CSV histórico: "
                + ", ".join(sorted(faltantes))
            )

        for fila in lector:
            permiso = normalizar_permiso(
                fila.get("Permiso")
            )

            marca = (
                fila.get("Franquicia/Marca") or ""
            ).strip()

            if not permiso or not marca:
                continue

            por_permiso[permiso].append(fila)

    if not por_permiso:
        raise RuntimeError(
            "No se encontraron permisos en el CSV histórico."
        )

    return por_permiso


def cargar_estaciones_actuales():
    with ARCHIVO_GASOLINERAS.open(
        "r", encoding="utf-8-sig"
    ) as archivo:
        datos = json.load(archivo)

    estaciones = datos.get("estaciones", [])

    if not isinstance(estaciones, list):
        raise RuntimeError(
            "La estructura de gasolineras.json no es válida."
        )

    por_permiso = defaultdict(list)

    for estacion in estaciones:
        permiso = normalizar_permiso(
            estacion.get("permiso")
        )

        if permiso:
            por_permiso[permiso].append(estacion)

    return por_permiso, len(estaciones)


def cargar_permisos_manuales():
    resultado = {}

    with ARCHIVO_MANUAL.open(
        "r", encoding="utf-8-sig", newline=""
    ) as archivo:
        lector = csv.DictReader(archivo)

        if not {"permiso", "marca"}.issubset(
            set(lector.fieldnames or [])
        ):
            raise RuntimeError(
                "El CSV manual debe tener las columnas "
                "'permiso' y 'marca'."
            )

        for fila in lector:
            permiso = normalizar_permiso(
                fila.get("permiso")
            )
            marca = (fila.get("marca") or "").strip()

            if not permiso or not marca:
                continue

            if (
                permiso in resultado
                and resultado[permiso].casefold()
                != marca.casefold()
            ):
                raise RuntimeError(
                    "El catálogo manual contiene marcas "
                    f"contradictorias para {permiso}."
                )

            resultado[permiso] = marca

    return resultado


def main():
    print("\n=== GENERADOR DE CANDIDATOS CRE ===")
    print("Costo: $0 MXN")
    print("Asignación automática: DESACTIVADA\n")

    historico = cargar_historico()
    estaciones, total_estaciones = (
        cargar_estaciones_actuales()
    )
    manuales = cargar_permisos_manuales()

    candidatos = []
    marcas_historicas_por_permiso = {}

    permisos_historicos_con_conflicto = set()

    for permiso, filas in historico.items():
        marcas = {
            (fila.get("Franquicia/Marca") or "").strip()
            for fila in filas
            if (fila.get("Franquicia/Marca") or "").strip()
        }

        if len(marcas) > 1:
            permisos_historicos_con_conflicto.add(
                permiso
            )
        elif marcas:
            marcas_historicas_por_permiso[permiso] = (
                next(iter(marcas))
            )

    permisos_historicos = set(
        marcas_historicas_por_permiso
    )

    permisos_actuales = set(estaciones)

    permisos_con_coincidencia = (
        permisos_historicos & permisos_actuales
    )

    permisos_sin_estacion_actual = (
        permisos_historicos - permisos_actuales
    )

    permisos_manuales_en_historico = (
        permisos_historicos & set(manuales)
    )

    conteo_excluidos_manuales = 0
    conteo_excluidos_identificados = 0
    conteo_candidatos = 0

    permisos_con_varias_estaciones = {
        permiso
        for permiso, lista in estaciones.items()
        if len(lista) > 1
    }

    for permiso in sorted(permisos_con_coincidencia):
        if permiso in permisos_historicos_con_conflicto:
            continue

        # Las verificaciones manuales siempre prevalecen.
        if permiso in manuales:
            conteo_excluidos_manuales += len(
                estaciones[permiso]
            )
            continue

        marca_historica = (
            marcas_historicas_por_permiso[permiso]
        )

        fila_historica = historico[permiso][0]

        for estacion in estaciones[permiso]:
            marca_actual = (
                estacion.get("marca") or ""
            ).strip()

            # No incluir estaciones que ya tienen marca.
            if marca_actual.casefold() != "no identificada":
                conteo_excluidos_identificados += 1
                continue

            candidatos.append({
                "Permiso_CNE": permiso,
                "ID_estacion": estacion.get("id", ""),
                "Nombre_actual": estacion.get("nombre", ""),
                "Marca_actual": marca_actual,
                "Marca_historica_CRE": marca_historica,
                "Fecha_referencia_CRE": FECHA_CRE,
                "Razon_social_CRE": (
                    fila_historica.get("Razón social", "")
                ),
                "Direccion_CRE": (
                    fila_historica.get("Dirección", "")
                ),
                "Colonia_CRE": (
                    fila_historica.get("Colonia", "")
                ),
                "Codigo_postal_CRE": (
                    fila_historica.get("Código Postal", "")
                ),
                "Municipio_CRE": (
                    fila_historica.get("Municipio", "")
                ),
                "Entidad_federativa_CRE": (
                    fila_historica.get(
                        "Entidad Federativa", ""
                    )
                ),
                "Tipo_estacion_CRE": (
                    fila_historica.get("Tipo de estación", "")
                ),
                "Latitud": estacion.get("lat", ""),
                "Longitud": estacion.get("lng", ""),
                "Estado_revision": "PENDIENTE",
                "Permiso_con_varias_estaciones": (
                    "SI"
                    if permiso in permisos_con_varias_estaciones
                    else "NO"
                ),
            })

            conteo_candidatos += 1

    candidatos.sort(
        key=lambda fila: (
            fila["Marca_historica_CRE"].casefold(),
            fila["Entidad_federativa_CRE"].casefold(),
            fila["Municipio_CRE"].casefold(),
            fila["Permiso_CNE"],
        )
    )

    campos = [
        "Permiso_CNE",
        "ID_estacion",
        "Nombre_actual",
        "Marca_actual",
        "Marca_historica_CRE",
        "Fecha_referencia_CRE",
        "Razon_social_CRE",
        "Direccion_CRE",
        "Colonia_CRE",
        "Codigo_postal_CRE",
        "Municipio_CRE",
        "Entidad_federativa_CRE",
        "Tipo_estacion_CRE",
        "Latitud",
        "Longitud",
        "Estado_revision",
        "Permiso_con_varias_estaciones",
    ]

    with SALIDA_CSV.open(
        "w", encoding="utf-8-sig", newline=""
    ) as archivo:
        escritor = csv.DictWriter(
            archivo,
            fieldnames=campos
        )
        escritor.writeheader()
        escritor.writerows(candidatos)

    conteo_por_marca = Counter(
        fila["Marca_historica_CRE"]
        for fila in candidatos
    )

    informe = {
        "fuente": str(ARCHIVO_HISTORICO),
        "fecha_referencia_cre": FECHA_CRE,
        "asignacion_automatica": False,
        "total_estaciones_actuales": total_estaciones,
        "permisos_historicos_unicos": len(
            permisos_historicos
        ),
        "permisos_historicos_con_conflicto": len(
            permisos_historicos_con_conflicto
        ),
        "permisos_historicos_presentes_actualmente": len(
            permisos_con_coincidencia
        ),
        "permisos_historicos_sin_estacion_actual": len(
            permisos_sin_estacion_actual
        ),
        "permisos_manuales_en_fuente_historica": len(
            permisos_manuales_en_historico
        ),
        "estaciones_excluidas_por_verificacion_manual":
            conteo_excluidos_manuales,
        "estaciones_excluidas_por_tener_marca_actual":
            conteo_excluidos_identificados,
        "candidatos_generados": conteo_candidatos,
        "permisos_con_varias_estaciones_actuales": len(
            permisos_con_varias_estaciones
        ),
        "candidatos_por_marca_historica": [
            {
                "marca_historica": marca,
                "estaciones_candidatas": cantidad,
            }
            for marca, cantidad in sorted(
                conteo_por_marca.items(),
                key=lambda elemento: elemento[0].casefold()
            )
        ],
        "nota": (
            "La marca CRE es un dato histórico de 2020. "
            "No representa una verificación de la marca "
            "comercial actual. Los candidatos permanecen "
            "sin identificar hasta su verificación manual. "
            "Las asociaciones de permisos_marcas.csv "
            "siempre tienen prioridad."
        ),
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
    print(f"Estaciones actuales: {total_estaciones}")
    print(
        "Permisos históricos únicos: "
        f"{len(permisos_historicos)}"
    )
    print(
        "Permisos históricos presentes actualmente: "
        f"{len(permisos_con_coincidencia)}"
    )
    print(
        "Permisos manuales excluidos: "
        f"{len(permisos_manuales_en_historico)}"
    )
    print(
        "Estaciones excluidas por catálogo manual: "
        f"{conteo_excluidos_manuales}"
    )
    print(
        "Estaciones excluidas por marca ya identificada: "
        f"{conteo_excluidos_identificados}"
    )
    print(
        "Candidatos generados: "
        f"{conteo_candidatos}"
    )

    print("\nCandidatos por marca histórica:")
    for marca, cantidad in sorted(
        conteo_por_marca.items(),
        key=lambda elemento: elemento[0].casefold()
    ):
        print(f"- {marca}: {cantidad}")

    print("\nArchivos generados:")
    print(f"- {SALIDA_CSV}")
    print(f"- {SALIDA_JSON}")
    print("\nNo se modificó ningún archivo del proyecto.")


if __name__ == "__main__":
    main()
