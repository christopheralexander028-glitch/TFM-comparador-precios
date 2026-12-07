"""
consum.py - Bronze (JSON crudo) + Silver (CSV limpio) para Consum.

Ejecutar desde la RAIZ del repo, con el venv activo:
    python scripts/consum.py

Endpoint (API interna de la tienda online, sin sesion):
    https://tienda.consum.es/api/rest/V1.0/catalog/product/code/{codigo}?showRecommendations=false

El codigo es el numero final de la URL de la ficha:
    https://tienda.consum.es/es/p/leche-entera-brik/7080596  ->  7080596

OJO: el robots.txt de Consum restringe a los robots. Usar solo con fines
academicos, pocas peticiones y con pausa entre ellas (ver docs, limitaciones).
"""
import csv
import json
import re
import time
from datetime import datetime
from pathlib import Path

import requests

# ---------------------------------------------------------------- CONFIG
PRODUCT_CODES = [
    # Aceites
    "7414808", "7285240", "7281074", "7265705", "7285166", "7285179",
    # Huevos
    "7385631", "7098382", "7405038",
    # Leches y bebidas vegetales (solo unidad; sin packs de 6)
    "7080596", "7080604", "7080612", "7355980", "7113764", "7417004",
    # Arroz
    "7022762", "7022754", "7095610", "7022726",
    # Legumbres
    "7316763", "7043987", "7043979", "7466043", "7316755", "7412914",
    "7316784", "7043982",
    # Pasta
    "7060536", "7262488", "7060531", "7259104",
    # Azucar
    "2453884", "7384196",
    # Lacteos
    "7340784", "7463904", "7192037", "7199636", "7432735", "7199776",
    # Pizzas y pan
    "7142474", "7142479", "7194884", "7194889",
    # Cacao, cafe y cereales
    "7252489", "7078587", "7045255", "7045268", "7386118", "7386105",
    # Agua
    "7099646", "7075299", "7169993",
    # Cereales
    "7256873", "7427933",
]

URL_BASE = (
    "https://tienda.consum.es/api/rest/V1.0/catalog/product/code/"
    "{}?showRecommendations=false"
)
HEADERS = {"User-Agent": "Mozilla/5.0 (proyecto academico TFM)"}
PAUSA = 1.5

BRONZE_DIR = Path("data/bronze/consum")
SILVER_FILE = Path("data/silver/consum_silver.csv")

COLUMNAS = [
    "supermercado", "producto_id", "ean", "nombre", "marca", "precio",
    "precio_anterior", "precio_por_unidad_ref", "unidad_ref", "tamano",
    "formato_tamano", "fecha_consulta", "almacen", "formato_original",
]


# ---------------------------------------------------------------- BRONZE
def descargar_producto(codigo):
    r = requests.get(URL_BASE.format(codigo), headers=HEADERS, timeout=30)
    r.raise_for_status()
    datos = r.json()
    BRONZE_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%dT%H%M%S")
    ruta = BRONZE_DIR / f"{codigo}_{ts}.json"
    ruta.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    return datos


# ---------------------------------------------------------------- SILVER
def a_float(texto):
    return float(str(texto).replace(",", "."))


def separar_formato(descripcion):
    """'Leche Entera Brik 1 L' -> (1.0, 'l', '1 L'); packs '6 x 1 L' -> (6.0, 'l', ...)."""
    if not descripcion:
        return None, None, None
    d = descripcion.strip()
    # pack: 6 x 1 L, 2x250 g
    m = re.search(r"(\d+)\s*x\s*([\d.,]+)\s*(kg|g|l|ml|cl)\b", d, re.I)
    if m:
        n, cant, u = int(m.group(1)), a_float(m.group(2)), m.group(3).lower()
        return n * cant, u, m.group(0)
    # simple: 1 L, 500 g, 750 ml
    m = re.search(r"([\d.,]+)\s*(kg|g|l|ml|cl)\b", d, re.I)
    if m:
        return a_float(m.group(1)), m.group(2).lower(), m.group(0)
    # unidades: 12 unidades / 12 uds
    m = re.search(r"(\d+)\s*(unidades|uds?|ud)\b", d, re.I)
    if m:
        return float(m.group(1)), "ud", m.group(0)
    # docena: "Docena" -> 12 unidades
    if re.search(r"\bdocena\b", d, re.I):
        return 12.0, "ud", "Docena"
    return None, None, None


def unidad_ref_desde(unit_type):
    """'1 L' -> ('l', 1.0); '1 KG' -> ('kg', 1.0)."""
    if not unit_type:
        return None, None
    m = re.search(r"([\d.,]+)\s*([a-zA-Z]+)", unit_type)
    if not m:
        return None, None
    u = m.group(2).lower()
    u = {"litro": "l", "litros": "l", "kilo": "kg", "kilos": "kg",
         "dc": "docena", "doc": "docena"}.get(u, u)
    return u, a_float(m.group(1))


def limpiar_producto(datos, codigo):
    pd_ = datos.get("productData", {})
    price_data = datos.get("priceData", {})

    precios = price_data.get("prices", [])
    valor = precios[0].get("value", {}) if precios else {}
    precio = valor.get("centAmount")
    precio_unidad = valor.get("centUnitAmount")

    unidad_ref, base = unidad_ref_desde(price_data.get("unitPriceUnitType"))
    # Si la referencia fuera "100 g" habria que reescalar a 1 kg
    if precio_unidad is not None and base and base != 1.0:
        precio_unidad = round(precio_unidad / base, 4)

    descripcion = pd_.get("description") or pd_.get("name")
    tamano, formato, original = separar_formato(descripcion)

    return {
        "supermercado": "consum",
        "producto_id": datos.get("code", codigo),
        "ean": datos.get("ean"),
        "nombre": pd_.get("name"),
        "marca": (pd_.get("brand") or {}).get("name"),
        "precio": precio,
        "precio_anterior": None,  # pendiente: mirar el bloque "offers" si hay ofertas
        "precio_por_unidad_ref": precio_unidad,
        "unidad_ref": unidad_ref,
        "tamano": tamano,
        "formato_tamano": formato,
        "fecha_consulta": datetime.now().strftime("%Y-%m-%d"),
        "almacen": "sin_cp",
        "formato_original": original,
    }


# ---------------------------------------------------------------- MAIN
def main():
    filas = []
    for codigo in PRODUCT_CODES:
        try:
            datos = descargar_producto(codigo)
            filas.append(limpiar_producto(datos, codigo))
            print(f"OK    {codigo}")
        except Exception as e:
            print(f"ERROR {codigo}: {e}")
        time.sleep(PAUSA)

    SILVER_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(SILVER_FILE, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNAS)
        w.writeheader()
        w.writerows(filas)
    print(f"\n{len(filas)} productos guardados en {SILVER_FILE}")


if __name__ == "__main__":
    main()
