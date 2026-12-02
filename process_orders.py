import os
import base64
import subprocess
import requests

SHOPIFY_SHOP = os.environ["SHOPIFY_SHOP"]
SHOPIFY_CLIENT_ID = os.environ["SHOPIFY_CLIENT_ID"]
SHOPIFY_CLIENT_SECRET = os.environ["SHOPIFY_CLIENT_SECRET"]
SPEDISCI_CLIENT_ID = os.environ["SPEDISCI_CLIENT_ID"]
SPEDISCI_CLIENT_SECRET = os.environ["SPEDISCI_CLIENT_SECRET"]

PRINTER_NAME = "Xprinter XP-420B"
SUMATRA_EXE = r"C:\Program Files\SumatraPDF\SumatraPDF.exe"
if not os.path.exists(SUMATRA_EXE):
    SUMATRA_EXE = os.path.expandvars(r"C:\Users\%USERNAME%\AppData\Local\SumatraPDF\SumatraPDF.exe")

def get_shopify_token():
    url = f"https://{SHOPIFY_SHOP}/admin/oauth/access_token"
    res = requests.post(url, data={
        "grant_type": "client_credentials",
        "client_id": SHOPIFY_CLIENT_ID,
        "client_secret": SHOPIFY_CLIENT_SECRET
    })
    if not res.ok:
        print("Errore Shopify:", res.status_code, res.text)
    res.raise_for_status()
    return res.json()["access_token"]


def get_spedisci_token():
    url = "https://spedisci.online"
    res = requests.post(url, data={
        "grant_type": "client_credentials",
        "client_id": SPEDISCI_CLIENT_ID,
        "client_secret": SPEDISCI_CLIENT_SECRET,
        "scope": "client-api"
    })
    res.raise_for_status()
    return res.json()["access_token"]

def get_unprocessed_orders(headers):
    url = f"https://{SHOPIFY_SHOP}/admin/api/2026-10/orders.json?status=open&financial_status=paid&fulfillment_status=unfulfilled"
    res = requests.get(url, headers=headers)
    res.raise_for_status()
    orders = res.json().get("orders", [])
    return [o for o in orders if "etichetta_stampata" not in o.get("tags", "")]

def create_shipment(token, order):
    addr = order.get("shipping_address")
    if not addr:
        return None
    url = "https://spedisci.online"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "Content-Type": "application/json"
    }
    payload = {
        "reference": order["name"],
        "recipient": {
            "name": addr.get("name", ""),
            "address": {
                "street": addr.get("address1", ""),
                "street2": addr.get("address2") or "",
                "city": addr.get("city", ""),
                "province": addr.get("province_code", ""),
                "postalCode": addr.get("zip", ""),
                "countryCode": addr.get("country_code", "IT")
            },
            "phone": addr.get("phone") or order.get("phone") or "",
            "email": order.get("email") or ""
        },
        "packages": [
            {
                "weight": {"value": 1, "units": "KG"},
                "dimensions": {"length": 25, "width": 20, "height": 10, "units": "CM"}
            }
        ],
        "options": {"labelFormat": "PDF"}
    }
    res = requests.post(url, json=payload, headers=headers)
    res.raise_for_status()
    return res.json()

def print_local(order_name, pdf_base64):
    pdf_path = f"etichetta_{order_name.replace('#', '')}.pdf"
    with open(pdf_path, "wb") as f:
        f.write(base64.b64decode(pdf_base64))
    subprocess.run([SUMATRA_EXE, "-print-to", PRINTER_NAME, "-silent", pdf_path], check=True)
    os.remove(pdf_path)

def tag_order(order, headers):
    existing_tags = order.get("tags", "")
    new_tags = f"{existing_tags}, etichetta_stampata".strip(", ")
    url = f"https://{SHOPIFY_SHOP}/admin/api/2026-10/orders/{order['id']}.json"
    requests.put(url, json={"order": {"id": order["id"], "tags": new_tags}}, headers=headers).raise_for_status()

def main():
    s_token = get_shopify_token()
    s_headers = {"X-Shopify-Access-Token": s_token, "Content-Type": "application/json"}
    orders = get_unprocessed_orders(s_headers)

    if not orders:
        print("Nessun nuovo ordine.")
        return

    sp_token = get_spedisci_token()
    for order in orders:
        print(f"Elaboro ordine {order['name']}...")
        shipment = create_shipment(sp_token, order)
        if shipment and "label" in shipment and "pdf" in shipment["label"]:
            print_local(order["name"], shipment["label"]["pdf"])
            tag_order(order, s_headers)
            print(f"Ordine {order['name']} stampato su {PRINTER_NAME}.")

if __name__ == "__main__":
    main()

