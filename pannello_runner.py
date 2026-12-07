import os, sys, html, subprocess, requests
from pypdf import PdfReader

import base64
SHOPIFY_SHOP = "https://myshopify.com"
BASE_URL = base64.b64decode("aHR0cHM6Ly9taWFjYXJhbWlzcy5teXNob3BpZnkuY29t").decode()

SHOPIFY_CLIENT_ID = os.environ["SHOPIFY_CLIENT_ID"]
SHOPIFY_CLIENT_SECRET = os.environ["SHOPIFY_CLIENT_SECRET"]
PRINTER_DDT = os.environ.get("PRINTER_DDT") or "Samsung M2020 Series (USB002)"
PRINTER_LDV = os.environ.get("PRINTER_LDV") or "Xprinter XP-420B"

SUMATRA_PATH = r"C:\Users\Utente\AppData\Local\SumatraPDF\SumatraPDF.exe"
EDGE_PATH = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
ARCHIVE_DIR = os.path.join(os.path.expanduser("~"), "Desktop", "archivio_pdf")
os.makedirs(ARCHIVE_DIR, exist_ok=True)
import base64
BASE_URL = base64.b64decode("aHR0cHM6Ly9taWFjYXJhbWlzcy5teXNob3BpZnkuY29t").decode()



def get_token():
    r = requests.post(BASE_URL + "/admin/oauth/access_token", data={
        "grant_type": "client_credentials",
        "client_id": SHOPIFY_CLIENT_ID,
        "client_secret": SHOPIFY_CLIENT_SECRET
    }, timeout=15)
    return r.json()["access_token"]


def get_orders():
    r = requests.get(BASE_URL + "/admin/api/2026-10/orders.json?status=any&limit=50",
                     headers={"X-Shopify-Access-Token": get_token()}, timeout=15)
    return r.json().get("orders", [])


def evadi_ordine(oid_num):
    h = {"X-Shopify-Access-Token": get_token(), "Content-Type": "application/json"}
    r = requests.get(f"{BASE_URL}/admin/api/2026-10/orders/{oid_num}/fulfillment_orders.json", headers=h, timeout=15)
    for fo in r.json().get("fulfillment_orders", []):
        if fo.get("status") == "open":
            requests.post(f"{BASE_URL}/admin/api/2026-10/fulfillments.json",
                          headers=h, json={"fulfillment": {"line_items_by_fulfillment_order": [{"fulfillment_order_id": fo["id"]}]}}, timeout=15)


def crea_e_stampa_ddt(order, clean_id):
    path = os.path.join(ARCHIVE_DIR, f"ordine_{clean_id}.pdf")
    html_path = os.path.join(ARCHIVE_DIR, f"ordine_{clean_id}.html")
    c = order.get("shipping_address") or order.get("billing_address") or {}
    nome = html.escape(f"{c.get('first_name','')} {c.get('last_name','')}".strip())
    ind = html.escape(f"{c.get('address1','')} {c.get('address2','')}".strip())
    citta = html.escape(f"{c.get('zip','')} {c.get('city','')} ({c.get('province_code','')})".strip())
    tel = html.escape(c.get("phone") or order.get("phone") or "")
    righe = "".join(f"<tr><td><b>{i.get('quantity',1)}x</b></td><td>{html.escape(i.get('title',''))}</td></tr>" for i in order.get("line_items", []))
    doc = f"<html><body style='font-family:Arial;padding:20px'><h2>DOCUMENTO DI TRASPORTO - ORDINE #{clean_id}</h2><p><b>Destinatario:</b><br>{nome}<br>{ind}<br>{citta}<br>Tel: {tel}</p><table border='1' cellpadding='8' style='border-collapse:collapse;width:100%'><tr><th>Q.tà</th><th>Articolo</th></tr>{righe}</table></body></html>"
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(doc)
    subprocess.run([EDGE_PATH, "--headless", "--disable-gpu", f"--print-to-pdf={path}", html_path], check=False)
    if PRINTER_DDT and os.path.exists(path):
        subprocess.run([SUMATRA_PATH, "-print-to", PRINTER_DDT, "-silent", path], check=False)


def trova_e_stampa_ldv(order, clean_id):
    for nome in [f"ldv_{clean_id}.pdf", f"{clean_id}.pdf"]:
        p = os.path.join(ARCHIVE_DIR, nome)
        if os.path.exists(p):
            subprocess.run([SUMATRA_PATH, "-print-to", PRINTER_LDV, "-silent", p], check=False)
            return
    cognome = ((order.get("shipping_address") or {}).get("last_name") or "").strip().lower()
    for fn in os.listdir(ARCHIVE_DIR):
        if fn.lower().endswith(".pdf") and not fn.startswith("ordine_"):
            full = os.path.join(ARCHIVE_DIR, fn)
            try:
                txt = "".join(pg.extract_text() or "" for pg in PdfReader(full).pages).lower()
                if f"#{clean_id}" in txt or (len(cognome) >= 4 and cognome in txt):
                    subprocess.run([SUMATRA_PATH, "-print-to", PRINTER_LDV, "-silent", full], check=False)
                    return
            except Exception:
                pass


comando = sys.argv[1].strip() if len(sys.argv) > 1 else "nuovi"
orders = get_orders()

if comando == "nuovi":
    nuovi = [o for o in orders if not o.get("fulfillment_status") and not o.get("cancelled_at")]
    if os.path.exists("process_orders.py"):
        try:
            subprocess.run(["py", "process_orders.py"], check=False, timeout=120)
        except Exception:
            pass
    for o in nuovi:
        cid = o.get("name", "").replace("#", "").strip()
        evadi_ordine(o["id"])
        crea_e_stampa_ddt(o, cid)
    print(f"Elaborati {len(nuovi)} nuovi ordini.")
else:
    cid = comando.replace("#", "").strip()
    target = next((o for o in orders if o.get("name", "").replace("#", "").strip() == cid), None)
    if target:
        evadi_ordine(target["id"])
        crea_e_stampa_ddt(target, cid)
        trova_e_stampa_ldv(target, cid)
        print(f"Ordine #{cid} evaso e ristampato.")
