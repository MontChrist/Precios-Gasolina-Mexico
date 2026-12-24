
from actualizar_precios import normalizar_marca_catalogo

pruebas = {
    "Ener": "Ener",
    "ENER": "Ener",
    "Enerser": "Enerser",
    "Total Gas": "Total Gas",
    "TOTAL GAS": "Total Gas",
    "TotalEnergies": "TotalEnergies",
}

errores = 0

print("\n=== PRUEBA DE NORMALIZACION DE MARCAS ===\n")

for entrada, esperado in pruebas.items():

    resultado = normalizar_marca_catalogo(entrada)

    correcto = resultado == esperado

    print(
        ("OK" if correcto else "ERROR")
        + f": {entrada} -> {resultado}"
    )

    if not correcto:
        errores += 1

print("\n========================================")

if errores:
    print(f"RESULTADO: {errores} PRUEBAS FALLIDAS")
    raise SystemExit(1)

print("RESULTADO: TODAS LAS PRUEBAS CORRECTAS")
