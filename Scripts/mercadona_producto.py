"""
Bronze -> Silver para productos de Mercadona.

Bronze: guardamos el JSON tal cual llega de la fuente.
Silver: extraemos solo los campos que nos interesan y los dejamos limpios.

Antes de usarlo:  pip install requests
"""

import csv
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

# --- Configuración ---------------------------------------------------------
# Números que aparecen en la URL de cada producto (tienda.mercadona.es/product/4240/...)
# Para añadir un producto, solo tienes que añadir su número a esta lista.
PRODUCT_IDS = ["4240", "4241","4717","4740","4040","4041","30167","31505","31504","10380","10379", "10382","10381","10384","10383","23912","23908","14707","14706","15648","15647","5044","5063","5002","5184","5214","26029","26019","26000","5124","67609","5330","26030","6331","6245","6326","6250","19897","22349","20559","20512","68106","22313","20029","20001","63581","63627","63580","63628","82324","83886","20919","8914","11178","13593","14799","11021","23448","28035","23449","27366","27367","22966","86341"]
WAREHOUSE = "2465"           # código de almacén de tu zona
URL_BASE = "https://tienda.mercadona.es/api/products/{}/"
PARAMS = {"lang": "es", "wh": WAREHOUSE}
HEADERS = {"User-Agent": "Mozilla/5.0 (proyecto academico TFM)"}

BRONZE_DIR = Path("data/bronze/mercadona")
BRONZE_DIR.mkdir(parents=True, exist_ok=True)


# --- BRONZE: descargar y guardar sin modificar -----------------------------
def descargar_producto(product_id: str) -> dict:
    url = URL_BASE.format(product_id)
    respuesta = requests.get(url, params=PARAMS, headers=HEADERS, timeout=15)
    respuesta.raise_for_status()  # lanza un error si la respuesta no es 200
    datos = respuesta.json()

    # Guardamos el dato original con fecha y hora de descarga
    ahora = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    ruta = BRONZE_DIR / f"{product_id}_{WAREHOUSE}_{ahora}.json"
    ruta.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Bronze guardado en: {ruta}")
    return datos


# --- SILVER: quedarnos con los campos útiles --------------------------------
def a_float(valor):
    """Convierte '3.60' o '3,60' a número. Si no se puede, devuelve None."""
    if valor is None:
        return None
    try:
        return float(str(valor).replace(",", "."))
    except ValueError:
        return None


def limpiar_producto(datos: dict) -> dict:
    # Los precios suelen venir dentro de un bloque aparte. Usamos .get()
    # para que no falle si algún campo no existe.
    precios = datos.get("price_instructions", {}) or {}

    return {
        "supermercado": "Mercadona",
        "producto_id": datos.get("id"),
        "ean": datos.get("ean"),
        "nombre": datos.get("display_name"),
        "marca": datos.get("brand"),
        "precio": a_float(precios.get("unit_price")),
        "precio_anterior": a_float(precios.get("previous_unit_price")),
        "precio_por_unidad_ref": a_float(precios.get("reference_price")),
        "unidad_ref": precios.get("reference_format"),  # por ejemplo "L" o "kg"
        "tamano": precios.get("unit_size"),
        "formato_tamano": precios.get("size_format"),
        "fecha_consulta": datetime.now(timezone.utc).isoformat(),
        "almacen": WAREHOUSE,
    }


if __name__ == "__main__":
    filas = []
    for product_id in PRODUCT_IDS:
        try:
            bruto = descargar_producto(product_id)
            filas.append(limpiar_producto(bruto))
        except requests.RequestException as error:
            # Si un producto falla, seguimos con el siguiente
            print(f"Error con el producto {product_id}: {error}")
        time.sleep(1.5)  # pausa de cortesía entre peticiones

    # Guardamos el resultado limpio (Silver) en un CSV
    if filas:
        silver_dir = Path("data/silver")
        silver_dir.mkdir(parents=True, exist_ok=True)
        ruta_csv = silver_dir / "mercadona_silver.csv"
        with open(ruta_csv, "w", newline="", encoding="utf-8") as f:
            escritor = csv.DictWriter(f, fieldnames=filas[0].keys())
            escritor.writeheader()
            escritor.writerows(filas)
        print(f"Silver guardado en: {ruta_csv} ({len(filas)} productos)")
