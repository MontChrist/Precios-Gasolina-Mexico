#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""Pruebas locales del analizador de fuentes; no requieren Internet."""

from fuentes_marcas import (
    normalizar_permiso,
    extraer_registros_g500,
    cruzar_permisos,
)

from fuentes_marcas import (
    clasificar_seccion_g500,
    consolidar_por_permiso,
)


def ejecutar_pruebas():
    errores = 0

    def comprobar(nombre, condicion):
        nonlocal errores
        if condicion:
            print(f"OK: {nombre}")
        else:
            print(f"ERROR: {nombre}")
            errores += 1

    print("\n=== PRUEBAS DE FUENTES DE MARCAS ===\n")

    comprobar(
        "Normalización de permiso",
        normalizar_permiso(" PL / 643 / EXP / ES / 2015 ")
        == "PL/643/EXP/ES/2015",
    )

    comprobar(
        "Rechazo de permiso con formato inválido",
        normalizar_permiso("PL/ABC/EXP/ES/2015") == "",
    )

    html_prueba = """
    <html><body>
      <table>
        <tr>
          <th>PERMISO CRE</th>
          <th>RAZON SOCIAL</th>
          <th>ESTADO</th>
          <th>NOMBRE DE LA ESTACION</th>
          <th>DOMICILIO</th>
        </tr>
        <tr>
          <td>PL/643/EXP/ES/2015</td>
          <td>PETRO SERVICIOS DEL SURESTE, S.A. DE C.V.</td>
          <td>CHIAPAS</td>
          <td>CARRETERA FEDERAL REFORMA</td>
          <td>REFORMA, CHIAPAS</td>
        </tr>
      </table>
    </body></html>
    """

    registros = extraer_registros_g500(
        html_prueba,
        "https://ejemplo.test/fuente",
    )

    comprobar(
        "Extracción de fila con permiso CNE",
        len(registros) == 1
        and registros[0]["permiso"] == "PL/643/EXP/ES/2015",
    )

    estaciones = [{
        "id": "2229",
        "permiso": "PL/643/EXP/ES/2015",
        "nombre": "PETRO SERVICIOS DEL SURESTE S.A. DE C.V.",
        "marca": "No identificada",
    }]

    coincidencias = cruzar_permisos(registros, estaciones, {})

    comprobar(
        "Cruce por permiso exacto",
        len(coincidencias) == 1
        and coincidencias[0]["id_estacion"] == "2229",
    )

    comprobar(
        "Candidato no se asigna automáticamente",
        len(coincidencias) == 1
        and coincidencias[0]["no_asignar_automaticamente"] is True
        and coincidencias[0]["vigencia_actual_confirmada"] is False,
    )

    catalogo_verificado = {
        "PL/643/EXP/ES/2015": "Pemex"
    }
    conflicto = cruzar_permisos(
        registros,
        estaciones,
        catalogo_verificado,
    )

    comprobar(
        "No sobrescribe una marca verificada diferente",
        len(conflicto) == 1
        and conflicto[0]["estado_revision"]
        == "conflicto_con_catalogo_verificado",
    )

    comprobar(
        "Permiso distinto no produce coincidencia",
        cruzar_permisos(
            registros,
            [{
                "id": "9999",
                "permiso": "PL/999/EXP/ES/2015",
                "nombre": "OTRA ESTACION",
                "marca": "No identificada",
            }],
            {},
        ) == [],
    )

    comprobar(
        "Clasifica facturación Mi App",
        clasificar_seccion_g500(
            "Estaciones que facturan en Mi App G500®."
        ) == "facturacion_app",
    )

    comprobar(
        "Clasifica facturación solo en efectivo",
        clasificar_seccion_g500(
            "Estaciones que facturan solo en efectivo en Mi App G500®."
        ) == "facturacion_efectivo",
    )

    comprobar(
        "Clasifica Escudería",
        clasificar_seccion_g500(
            "Estaciones con el programa Escudería G500®."
        ) == "escuderia",
    )

    comprobar(
        "No inventa una categoría para encabezados desconocidos",
        clasificar_seccion_g500(
            "Listado de estaciones participantes"
        ) == "seccion_no_identificada",
    )

    evidencias_prueba = [
        {
            "permiso": "PL/643/EXP/ES/2015",
            "tipo_evidencia": "facturacion_app",
        },
        {
            "permiso": "PL/643/EXP/ES/2015",
            "tipo_evidencia": "escuderia",
        },
    ]

    coincidencias_prueba = [{
        "permiso": "PL/643/EXP/ES/2015",
        "id_estacion": "2229",
        "estado_revision": "pendiente_verificacion_manual",
        "marca_catalogo_verificado": None,
    }]

    expedientes_prueba = consolidar_por_permiso(
        evidencias_prueba,
        coincidencias_prueba,
    )

    comprobar(
        "Consolida un solo expediente por permiso",
        len(expedientes_prueba) == 1,
    )

    comprobar(
        "Conserva las dos evidencias del permiso",
        expedientes_prueba[0]["numero_evidencias"] == 2,
    )

    comprobar(
        "Conserva los dos tipos de evidencia",
        set(expedientes_prueba[0]["tipos_evidencia"])
        == {"facturacion_app", "escuderia"},
    )
    
    print("\n====================================")
    if errores:
        print(f"RESULTADO: {errores} PRUEBA(S) FALLIDA(S)")
        raise SystemExit(1)

    print("RESULTADO: TODAS LAS PRUEBAS CORRECTAS")


if __name__ == "__main__":
    ejecutar_pruebas()
