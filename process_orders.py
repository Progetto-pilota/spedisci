import os
import base64
import tempfile
import subprocess
import requests

# Configurazione negozio e stampante
SHOPIFY_SHOP = "miacaramiss.myshopify.com"


SHOPIFY_CLIENT_ID = os.environ.get("SHOPIFY_CLIENT_ID", "")
SHOPIFY_CLIENT_SECRET = os.environ.get("SHOPIFY_CLIENT_SECRET", "")

# Sostituisci "tuo-sottodominio" con il prefisso del tuo pannello (es. se usi azienda.spedisci.online -> "azienda")
SPEDISCI_SUBDOMAIN = "angel"
SPEDISCI_CLIENT_ID = os.environ.get("SPEDISCI_CLIENT_ID", "")
SPEDISCI_CLIENT_SECRET = os.environ.get("SPEDISCI_CLIENT_SECRET", "")

PRINTER_NAME = "Xprinter XP-420B"
SUMATRA_PATH = r"C:\Program Files\SumatraPDF\SumatraPDF.exe"


def print_local(pdf_bytes):
    with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as tmp:
        tmp.write(pdf_bytes)
        tmp_path = tmp.name

    try:
        subprocess.run(
            [SUMATRA_PATH, "-print-to", PRINTER_NAME, "-silent", tmp_path],
            check=True
        )
        print(f"Stampa inviata con successo a {PRINTER_NAME}")
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def get_shopify_token():
    url = f"https://{SHOPIFY_SHOP}/admin/oauth/access_token"
    res = requests.post(url, data={
        "grant_type": "client_credentials",
        "client_id": SHOPIFY_CLIENT_ID,
        "client_secret": SHOPIFY_CLIENT_SECRET
    })
    if not res.ok:
        print("Errore Token Shopify:", res.status_code, res.text)
    res.raise_for_status()
    return res.json()["access_token"]


def get_unprocessed_orders(headers):
    url = f"https://{SHOPIFY_SHOP}/admin/api/2026-10/orders.json?status=open&financial_status=paid&fulfillment_status=unfulfilled"
    res = requests.get(url, headers=headers)
    if not res.ok:
        print("Errore Lettura Ordini Shopify:", res.status_code, res.text)
    res.raise_for_status()
    orders = res.json().get("orders", [])
    return [o for o in orders if "etichetta_stampata" not in o.get("tags", "")]


def tag_order(headers, order):
    order_id = order["id"]
    existing_tags = order.get("tags", "")
    new_tags = f"{existing_tags}, etichetta_stampata".strip(", ")
    url = f"https://{SHOPIFY_SHOP}/admin/api/2026-10/orders/{order_id}.json"
    res = requests.put(url, headers=headers, json={
        "order": {
            "id": order_id,
            "tags": new_tags
        }
    })
    res.raise_for_status()
    print(f"Tag 'etichetta_stampata' aggiunto all'ordine {order.get('name')}")


def get_spedisci_token():
    url = f"https://{SPEDISCI_SUBDOMAIN}.spedisci.online/oauth/token"
    res = requests.post(url, data={
        "grant_type": "client_credentials",
        "client_id": SPEDISCI_CLIENT_ID,
        "client_secret": SPEDISCI_CLIENT_SECRET,
        "scope": "client-api"
    })
    if not res.ok:
        print("Errore Token Spedisci.online:", res.status_code, res.text)
    res.raise_for_status()
    return res.json()["access_token"]



def create_shipment(token, order):
    addr = order.get("shipping_address")
    if not addr:
        print(f"Ordine {order.get('name')} senza indirizzo di spedizione, saltato.")
        return None

    url = f"https://{SPEDISCI_SUBDOMAIN}.spedisci.online/api/2026-09/shipments"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "Content-Type": "application/json"
    }

    total_weight_grams = sum(item.get("grams", 0) * item.get("quantity", 1) for item in order.get("line_items", []))
    weight_kg = max(round(total_weight_grams / 1000.0, 2), 1.0)

    payload = {
        "reference": order.get("name", ""),
        "recipient": {
            "name": f"{addr.get('first_name', '')} {addr.get('last_name', '')}".strip(),
            "company": addr.get("company") or "",
            "phone": addr.get("phone") or order.get("phone") or "0000000000",
            "email": order.get("email") or "",
            "address": {
                "street": f"{addr.get('address1', '')} {addr.get('address2', '')}".strip(),
                "city": addr.get("city", ""),
                "postalCode": addr.get("zip", ""),
                "province": addr.get("province_code", ""),
                "countryCode": addr.get("country_code", "IT")
            }
        },
        "packages": [
            {
                "weight": {
                    "value": weight_kg,
                    "unit": "kg"
                },
                "dimensions": {
                    "length": 20,
                    "width": 15,
                    "height": 10,
                    "unit": "cm"
                }
            }
        ]
    }

    res = requests.post(url, headers=headers, json=payload)
    if not res.ok:
        print("Errore Creazione Spedizione Spedisci.online:", res.status_code, res.text)
    res.raise_for_status()
    return res.json()

def main():
    print("Avvio controllo ordini Shopify...")
    s_token = get_shopify_token()
    s_headers = {
        "X-Shopify-Access-Token": s_token,
        "Content-Type": "application/json"
    }

    orders = get_unprocessed_orders(s_headers)
    if not orders:
        print("Nessun nuovo ordine da elaborare.")
        return

    print(f"Trovati {len(orders)} nuovi ordini da elaborare.")
    sp_token = get_spedisci_token()

    for order in orders:
        order_name = order.get("name")
        print(f"Elaborazione ordine {order_name}...")
        shipment = create_shipment(sp_token, order)
        if not shipment:
            continue

        pdf_b64 = shipment.get("label", {}).get("pdf")
        if pdf_b64:
            pdf_bytes = base64.b64decode(pdf_b64)
            print_local(pdf_bytes)
            tag_order(s_headers, order)
        else:
            print(f"Nessun PDF etichetta restituito per {order_name}: {shipment}")


if __name__ == "__main__":
    main()
