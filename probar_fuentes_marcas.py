#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""Pruebas locales del analizador de fuentes; no requieren Internet."""

from fuentes_marcas import (
    normalizar_permiso,
    extraer_registros_g500,
    cruzar_permisos,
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

    print("\n====================================")
    if errores:
        print(f"RESULTADO: {errores} PRUEBA(S) FALLIDA(S)")
        raise SystemExit(1)

    print("RESULTADO: TODAS LAS PRUEBAS CORRECTAS")


if __name__ == "__main__":
    ejecutar_pruebas()
