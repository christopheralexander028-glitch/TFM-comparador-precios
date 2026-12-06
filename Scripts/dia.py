"""
Bronze -> Silver para productos de Dia (dia.es).

La ficha de cada producto lleva incrustado un bloque JSON:
    <script id="vike_pageContext" type="application/json"> ... </script>
Dentro, en INITIAL_STATE -> product, estan el nombre, el precio, el precio por
litro/kg ("prices") y el formato ("product_info.subtitle": "Contenido neto: 1L").

Bronze: guardamos ese JSON tal cual llega.
Silver: extraemos los campos utiles, con las mismas columnas que mercadona.py y aldi.py.

Ejecutar desde la carpeta raiz del proyecto, con el venv activado:
    python Scripts/dia.py
"""

import csv
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

# --- Configuracion ---------------------------------------------------------
# El ID es el numero final de la URL del producto:
#   https://www.dia.es/aceites-salsas-y-especias/aceites/p/105  ->  "105"
# Para anadir un producto, anade su ID a esta lista.
#
# Dia solo usa el ID para localizar la ficha: la seccion de la URL da igual.
# Por eso usamos una ruta generica para todos los productos.
RUTA = "aceites-salsas-y-especias/aceites"

PRODUCT_IDS = [
    # aceites
    "27768", "104", "266129", "112529", "101", "49894",
    # huevos
    "274009", "274010", "306230",
    # leche y packs
    "608", "608P6", "504", "504P6", "607", "607P6",
    # bebidas vegetales
    "267682", "293332P6", "294324", "294324P6", "267684", "267684P6",
    # arroz
    "151", "5873", "53397", "28809",
    # legumbres
    "155", "1232", "1233", "210523", "154", "158", "58809",
    # pasta
    "520", "52208", "518", "50973",
    # azucar
    "81798", "304818",
    # yogures, flan, kefir
    "135285", "165956", "105814", "310847", "253810", "100604",
    # pizzas
    "30479", "56444",
    # pan de molde
    "77955", "266075",
    # cacao y cafe
    "238", "237", "218159", "1161", "120827", "306436",
    # agua
    "311507P6", "26996", "26995", "99265",
    # cereales
    "66956", "105429",
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (proyecto academico TFM)",
    "Accept-Language": "es-ES,es;q=0.9",
}
ZONA = "sin_cp"  # sin codigo postal elegido; el precio puede variar por zona

BRONZE_DIR = Path("data/bronze/dia")
BRONZE_DIR.mkdir(parents=True, exist_ok=True)


# --- BRONZE: descargar y guardar sin modificar -----------------------------
def extraer_bloque_json(html: str) -> dict:
    """Devuelve el JSON del bloque <script id="vike_pageContext">."""
    patron = r'<script id="vike_pageContext"[^>]*>(.*?)</script>'
    m = re.search(patron, html, re.S)
    if not m:
        raise ValueError("No se encontro el bloque vike_pageContext")
    return json.loads(m.group(1))


def descargar_producto(product_id: str) -> dict:
    url = f"https://www.dia.es/{RUTA}/p/{product_id}"
    respuesta = requests.get(url, headers=HEADERS, timeout=20)
    respuesta.raise_for_status()
    datos = extraer_bloque_json(respuesta.text)

    ahora = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    destino = BRONZE_DIR / f"{product_id}_{ahora}.json"
    destino.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Bronze guardado en: {destino}")
    return datos


# --- SILVER: quedarnos con los campos utiles --------------------------------
def separar_formato(texto):
    """
    'Contenido neto: 1L' -> (1.0, 'l');  '6 x 1,5 L' -> (9.0, 'l');
    '500 g' -> (500.0, 'g'). Si no se puede, devuelve (None, None).
    """
    if not texto:
        return None, None
    pack = re.search(r"(\d+)\s*[xX]\s*([\d.,]+)\s*([a-zA-Z]+)", texto)
    try:
        if pack:
            total = int(pack.group(1)) * float(pack.group(2).replace(",", "."))
            return total, pack.group(3).lower()
        m = re.search(r"([\d.,]+)\s*([a-zA-Z]+)", texto)
        if m:
            return float(m.group(1).replace(",", ".")), m.group(2).lower()
    except ValueError:
        pass
    return None, None


def normalizar_unidad(medida):
    """'LITRO' -> 'l', 'KILO' -> 'kg', 'DOCENA' -> 'docena'. Si no la conoce, la deja en minusculas."""
    if not medida:
        return None
    mapa = {"litro": "l", "kilo": "kg", "kilogramo": "kg", "docena": "docena",
            "unidad": "ud", "100 gramos": "100g"}
    return mapa.get(medida.strip().lower(), medida.strip().lower())


def limpiar_producto(datos: dict, product_id: str) -> dict:
    producto = datos["INITIAL_STATE"]["product"]
    precios = producto.get("prices", {}) or {}
    titulo = (producto.get("primary_info") or {}).get("title")
    subtitulo = (producto.get("product_info") or {}).get("subtitle")
    tamano, formato = separar_formato(subtitulo)
    # Los huevos no traen "Contenido neto": el numero de unidades esta en el nombre
    if tamano is None and titulo:
        m_ud = re.search(r"(\d+)\s*unidades", titulo, re.I)
        if m_ud:
            tamano, formato = float(m_ud.group(1)), "ud"

    precio = precios.get("price")
    tachado = precios.get("strikethrough_price")
    # En Dia "strikethrough_price" es el precio sin descuento; si coincide, no hay oferta
    precio_anterior = tachado if (tachado is not None and precio is not None and tachado != precio) else None

    return {
        "supermercado": "Dia",
        "producto_id": producto.get("sku_id") or product_id,
        "ean": None,  # no aparece en la ficha
        "nombre": titulo,
        "marca": None,  # no hay campo de marca en la ficha; se deduce del nombre en el Gold
        "precio": precio,
        "precio_anterior": precio_anterior,
        "precio_por_unidad_ref": precios.get("price_per_unit"),
        "unidad_ref": normalizar_unidad(precios.get("measure_unit")),
        "tamano": tamano,
        "formato_tamano": formato,
        "fecha_consulta": datetime.now(timezone.utc).isoformat(),
        "almacen": ZONA,
        "formato_original": subtitulo,
    }


if __name__ == "__main__":
    filas = []
    for product_id in PRODUCT_IDS:
        try:
            bruto = descargar_producto(product_id)
            filas.append(limpiar_producto(bruto, product_id))
        except (requests.RequestException, ValueError, KeyError) as error:
            # Si un producto falla (o no existe en Dia), seguimos con el siguiente
            print(f"Error con el producto {product_id}: {error}")
        time.sleep(1.5)  # pausa de cortesia entre peticiones

    if filas:
        silver_dir = Path("data/silver")
        silver_dir.mkdir(parents=True, exist_ok=True)
        ruta_csv = silver_dir / "dia_silver.csv"
        with open(ruta_csv, "w", newline="", encoding="utf-8") as f:
            escritor = csv.DictWriter(f, fieldnames=filas[0].keys())
            escritor.writeheader()
            escritor.writerows(filas)
        print(f"Silver guardado en: {ruta_csv} ({len(filas)} productos)")