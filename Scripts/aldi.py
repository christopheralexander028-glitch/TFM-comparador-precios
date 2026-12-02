"""
Bronze -> Silver para productos de Aldi (aldi.es).

La web de Aldi incluye los datos del producto dentro de la propia página,
en un bloque <script id="__NEXT_DATA__"> con formato JSON. Leemos ese bloque.
Dentro hay un campo "apiData" que es un TEXTO con otro JSON, por lo que hay que
decodificar dos veces.

Bronze: guardamos el JSON de la página tal cual llega.
Silver: extraemos los campos útiles, con las mismas columnas que mercadona.py.

Ejecutar desde la carpeta raíz del proyecto, con el venv activado:
    python scripts/aldi.py
"""

import csv
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

# --- Configuración ---------------------------------------------------------
# El "slug" es la parte final de la URL del producto:
#   https://www.aldi.es/producto/cafe-soluble-411000.html  ->  cafe-soluble-411000
# Para añadir un producto, añade su slug a esta lista.
PRODUCT_SLUGS = [
    "aceite-de-oliva-suave-601186400",
    "aceite-de-oliva-suave-110500",
    "aceite-de-oliva-virgen-extra-662500",
    "aceite-de-oliva-virgen-extra-571000",  # OJO: este es de 750 ml, no de 1 L
    "aceite-de-girasol-111500",
    "aceite-refinado-de-girasol-112000",
    "leche-entera-80000",
    "leche-semidesnatada-80500",
    "leche-desnatada-81000",
    "bebida-de-avena-0percent-600943001",
    "bebida-de-soja-380700",
    "bebida-de-almendras-970000",
    "arroz-basmati-246400",
    "garbanzo-extra-500000",
    "garbanzos-cocidos-extra-501000",
    "alubias-blancas-cocidas-extra-501400",
    "alubias-rojas-601585700",
    "lenteja-500200",
    "lentejas-cocidas-extra-503200",
    "spaghetti-de-coccion-rapida-601669800",
    "spaghetti-793700",
    "macarron-rayado-558000",
    "macarrones-793500",
    "yogur-al-estilo-griego-natural-84200",
    "yogur-natural-al-estilo-griego-816501",
    "flan-de-vainilla-684500",
    "yogur-natural-952000",
    "kefir-de-vaca-ecologico-600556700",
    "yogur-de-sabores-681500",
    "pizza-de-jamon-y-queso-756500",
    "pizza-cuatro-quesos-754800",
    "pan-de-molde-blanco-249200",
    "pan-de-molde-integral-647600",
    "cacao-soluble-601872800",
    "cacao-instantaneo-601260000",
    "cafe-molido-gold-601790100",
    "cafe-en-grano-espresso-cremoso-601675100",
    "agua-mineral-con-gas-17400",
    "copos-de-maiz-0percent-azucares-anadidos-600375100",
    "copos-de-avena-integral-273600",
]

URL_BASE = "https://www.aldi.es/producto/{}.html"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (proyecto academico TFM)",
    "Accept-Language": "es-ES,es;q=0.9",
}
ZONA = "peninsula"  # Aldi avisa de que el precio puede variar en Baleares y Canarias

BRONZE_DIR = Path("data/bronze/aldi")
BRONZE_DIR.mkdir(parents=True, exist_ok=True)


# --- BRONZE: descargar y guardar sin modificar -----------------------------
def descargar_pagina(slug: str) -> dict:
    url = URL_BASE.format(slug)
    respuesta = requests.get(url, headers=HEADERS, timeout=15)
    respuesta.raise_for_status()

    # Buscamos el bloque JSON que la web incrusta en el HTML
    patron = r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>'
    coincidencia = re.search(patron, respuesta.text, re.S)
    if not coincidencia:
        raise ValueError(f"No se encontró __NEXT_DATA__ en {url}")
    datos = json.loads(coincidencia.group(1))

    ahora = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    ruta = BRONZE_DIR / f"{slug}_{ahora}.json"
    ruta.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Bronze guardado en: {ruta}")
    return datos


# --- SILVER: quedarnos con los campos útiles --------------------------------
def extraer_producto(datos: dict) -> dict:
    """Localiza el producto dentro de pageProps -> apiData (texto con JSON)."""
    page_props = datos["props"]["pageProps"]
    api_data = json.loads(page_props["apiData"])  # segunda decodificación
    for nombre_llamada, contenido in api_data:
        if nombre_llamada == "PRODUCT_DETAIL_GET":
            return contenido["res"]["products"][0]
    raise ValueError("No se encontró PRODUCT_DETAIL_GET en apiData")


def separar_formato(texto):
    """'200 g unidad' -> (200.0, 'g'). Si no se puede, devuelve (None, None)."""
    if not texto:
        return None, None
    # Packs: 'pack de 6 x 125 g' -> cantidad total = 6 * 125 = 750 g
    pack = re.search(r"(\d+)\s*x\s*([\d.,]+)\s*([a-zA-Z]+)", texto)
    if pack:
        try:
            total = int(pack.group(1)) * float(pack.group(2).replace(",", "."))
            return total, pack.group(3).lower()
        except ValueError:
            return None, None
    m = re.match(r"\s*([\d.,]+)\s*([a-zA-Z]+)", texto)
    if not m:
        return None, None
    try:
        return float(m.group(1).replace(",", ".")), m.group(2).lower()
    except ValueError:
        return None, None


def calcular_precio_ref(precio, tamano, formato):
    """
    Aldi no informa el precio por kg/l cuando el envase ya es de 1 kg o 1 l.
    Lo calculamos nosotros a partir del precio y del tamaño.
    Devuelve (precio_por_unidad, unidad) o (None, None) si no se puede.
    """
    if precio is None or tamano is None or not formato:
        return None, None
    a_base = {"kg": ("kg", 1), "g": ("kg", 1000), "l": ("l", 1),
              "ml": ("l", 1000), "cl": ("l", 100)}
    if formato not in a_base:
        return None, None
    unidad, divisor = a_base[formato]
    cantidad = tamano / divisor
    if cantidad <= 0:
        return None, None
    return round(precio / cantidad, 2), unidad


def limpiar_producto(producto: dict) -> dict:
    precio = producto.get("currentPrice", {}) or {}
    base = (precio.get("basePrice") or [{}])[0]  # precio por kg o litro
    tamano, formato = separar_formato(producto.get("salesUnit"))

    precio_ref = base.get("basePriceValue")
    unidad_ref = base.get("basePriceScale")
    if precio_ref is None:  # envases de 1 kg / 1 l: Aldi no da precio por unidad
        precio_ref, unidad_ref = calcular_precio_ref(
            precio.get("priceValue"), tamano, formato
        )

    return {
        "supermercado": "Aldi",
        "producto_id": producto.get("objectID"),
        "ean": None,  # Aldi no publica el EAN en esta página
        "nombre": producto.get("name"),
        "marca": (producto.get("brandName") or "").replace("®", "").strip(),
        "precio": precio.get("priceValue"),
        "precio_anterior": None,  # no aparece en este bloque
        "precio_por_unidad_ref": precio_ref,
        "unidad_ref": unidad_ref,  # por ejemplo "kg" o "l"
        "tamano": tamano,
        "formato_tamano": formato,
        "fecha_consulta": datetime.now(timezone.utc).isoformat(),
        "almacen": ZONA,
        # Campo extra: el texto original del formato, por si el parseo falla
        "formato_original": producto.get("salesUnit"),
    }


if __name__ == "__main__":
    filas = []
    for slug in PRODUCT_SLUGS:
        try:
            bruto = descargar_pagina(slug)
            filas.append(limpiar_producto(extraer_producto(bruto)))
        except (requests.RequestException, ValueError, KeyError) as error:
            # Si un producto falla (o no existe en Aldi), seguimos con el siguiente
            print(f"Error con el producto {slug}: {error}")
        time.sleep(1.5)  # pausa de cortesía entre peticiones

    if filas:
        silver_dir = Path("data/silver")
        silver_dir.mkdir(parents=True, exist_ok=True)
        ruta_csv = silver_dir / "aldi_silver.csv"
        with open(ruta_csv, "w", newline="", encoding="utf-8") as f:
            escritor = csv.DictWriter(f, fieldnames=filas[0].keys())
            escritor.writeheader()
            escritor.writerows(filas)
        print(f"Silver guardado en: {ruta_csv} ({len(filas)} productos)")