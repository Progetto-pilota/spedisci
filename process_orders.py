import os
import sys
import html
import time
import subprocess
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
import requests
from playwright.sync_api import sync_playwright

SHOPIFY_SHOP = "https://myshopify.com"
SHOPIFY_CLIENT_ID = os.environ.get("SHOPIFY_CLIENT_ID", "")
SHOPIFY_CLIENT_SECRET = os.environ.get("SHOPIFY_CLIENT_SECRET", "")

SPEDISCI_SUBDOMAIN = "angel"
PRINTER_NAME = "Xprinter XP-420B"
SUMATRA_PATH = r"C:\Program Files\SumatraPDF\SumatraPDF.exe"
ARCHIVE_DIR = r"C:\actions-runner\archivio_pdf"
os.makedirs(ARCHIVE_DIR, exist_ok=True)


def print_pdf_file(file_path):
    if not os.path.exists(file_path):
        return False
    try:
        subprocess.run([SUMATRA_PATH, "-print-to", PRINTER_NAME, "-silent", file_path], check=True)
        print(f"Stampato: {os.path.basename(file_path)}")
        return True
    except Exception as e:
        print(f"Errore stampa {file_path}: {e}")
        return False


def generate_order_pdf(browser, order, clean_order):
    order_pdf_path = os.path.join(ARCHIVE_DIR, f"ordine_{clean_order}.pdf")
    if os.path.exists(order_pdf_path):
        return order_pdf_path

    c = order.get("shipping_address") or order.get("billing_address") or {}
    nome = html.escape(f"{c.get('first_name', '')} {c.get('last_name', '')}".strip())
    ind = html.escape(f"{c.get('address1', '')} {c.get('address2', '')}".strip())
    citta = html.escape(f"{c.get('zip', '')} {c.get('city', '')} ({c.get('province_code', '')})".strip())
    tel = html.escape(c.get("phone") or order.get("phone") or "")
    note = html.escape(order.get("note") or "")
    tot = html.escape(f"{order.get('total_price', '0.00')} {order.get('currency', 'EUR')}")

    righe = "".join(
        f"<tr><td><b>{i.get('quantity', 1)}x</b></td><td>{html.escape(i.get('title', ''))} {html.escape(i.get('variant_title') or '')}</td></tr>"
        for i in order.get("line_items", [])
    )

    doc = f"""<html><head><meta charset="UTF-8"><style>
    @page{{size:100mm 150mm;margin:5mm}} body{{font-family:Arial;font-size:12px}}
    .box{{border:1px solid #000;padding:6px;margin:6px 0}} table{{width:100%;border-collapse:collapse}} td{{border-bottom:1px solid #ccc;padding:4px}}
    </style></head><body><h2>ORDINE #{html.escape(clean_order)}</h2>
    <div class="box"><b>{nome}</b><br>{ind}<br>{citta}<br>Tel: {tel}</div>
    <table>{righe}</table><p><b>Totale:</b> {tot}</p>
    {f"<div class='box'><b>Note:</b> {note}</div>" if note else ""}</body></html>"""

    page = browser.new_page()
    page.set_content(doc)
    page.pdf(path=order_pdf_path, width="100mm", height="150mm", print_background=True)
    page.close()
    return order_pdf_path
def get_shopify_token():
    res = requests.post(f"https://{SHOPIFY_SHOP}/admin/oauth/access_token", data={
        "grant_type": "client_credentials",
        "client_id": SHOPIFY_CLIENT_ID,
        "client_secret": SHOPIFY_CLIENT_SECRET
    })
    res.raise_for_status()
    return res.json()["access_token"]


def get_unprocessed_orders(headers):
    url = f"https://{SHOPIFY_SHOP}/admin/api/2026-10/orders.json?status=open&financial_status=paid&fulfillment_status=unfulfilled"
    res = requests.get(url, headers=headers)
    res.raise_for_status()
    return [o for o in res.json().get("orders", []) if "etichetta_stampata" not in o.get("tags", "")]


def tag_order(headers, order):
    new_tags = f"{order.get('tags', '')}, etichetta_stampata".strip(", ")
    url = f"https://{SHOPIFY_SHOP}/admin/api/2026-10/orders/{order['id']}.json"
    requests.put(url, headers=headers, json={"order": {"id": order["id"], "tags": new_tags}}).raise_for_status()


def process_orders_browser(orders, s_headers):
    base_url = f"https://{SPEDISCI_SUBDOMAIN}.spedisci.online"
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(storage_state=r"C:\actions-runner\spedisci_auth.json", accept_downloads=True)
        page = context.new_page()

        for order in orders:
            order_name = order.get("name", "")
            clean_order = order_name.replace("#", "").strip()
            order_pdf_path = generate_order_pdf(browser, order, clean_order)

            page.goto(f"{base_url}/shopify", wait_until="networkidle")
            page.wait_for_timeout(4000)

            row = page.locator("tr", has_text=order_name).first
            if row.count() > 0 and row.locator('input[type="checkbox"]').first.is_enabled():
                row.locator('input[type="checkbox"]').first.check()
                btn = page.locator('text="Spedisci selezionati"').first
                if btn.count() == 0:
                    for f in page.frames:
                        if f.locator('text="Spedisci selezionati"').count() > 0:
                            btn = f.locator('text="Spedisci selezionati"').first
                            break
                btn.click()
                page.wait_for_timeout(6000)

            page.goto(f"{base_url}/shippings", wait_until="networkidle")
            page.wait_for_timeout(5000)

            target_frame = next((f for f in page.frames if f.locator(f"text={clean_order}").count() > 0), page)
            ship_row = target_frame.locator("tr", has_text=clean_order).first
            if ship_row.count() == 0:
                print(f"Spedizione {order_name} non trovata, riprovo al prossimo ciclo.")
                continue

            ship_row.locator('input[type="checkbox"]').first.check()
            page.wait_for_timeout(1000)
            stampa_btn = target_frame.locator('button:has-text("Stampa PDF"):visible, a:has-text("Stampa PDF"):visible').first

            ldv_pdf_path = os.path.join(ARCHIVE_DIR, f"ldv_{clean_order}.pdf")
            try:
                with page.expect_download(timeout=12000) as download_info:
                    stampa_btn.click()
                download_info.value.save_as(ldv_pdf_path)
                print_pdf_file(order_pdf_path)
                print_pdf_file(ldv_pdf_path)
                tag_order(s_headers, order)
            except Exception as e:
                print(f"Errore download LDV {order_name}: {e}")

        browser.close()
ultimo_avviso = ""


class WebDashboardHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        global ultimo_avviso
        ordini_ids = {
            f.replace("ldv_", "").replace("ordine_", "").replace(".pdf", "")
            for f in os.listdir(ARCHIVE_DIR) if f.endswith(".pdf")
        }

        righe = ""
        for oid in sorted(ordini_ids, key=lambda x: int(x) if x.isdigit() else x, reverse=True):
            has_ord = os.path.exists(os.path.join(ARCHIVE_DIR, f"ordine_{oid}.pdf"))
            has_ldv = os.path.exists(os.path.join(ARCHIVE_DIR, f"ldv_{oid}.pdf"))
            b_ord = f'<button name="file" value="ordine_{oid}.pdf" class="btn-ord">📄 Ristampa Ordine</button>' if has_ord else '<button disabled>📄 Ordine N/D</button>'
            b_ldv = f'<button name="file" value="ldv_{oid}.pdf" class="btn-ldv">🚚 Ristampa LDV</button>' if has_ldv else '<button disabled>🚚 LDV N/D</button>'
            righe += f'<tr><td><b>#{html.escape(oid)}</b></td><td><form method="POST" action="/stampa" class="actions">{b_ord}{b_ldv}</form></td></tr>'

        avviso_html = f'<div class="alert">{html.escape(ultimo_avviso)}</div>' if ultimo_avviso else ""
        ultimo_avviso = ""

        pagina = f"""<!DOCTYPE html><html lang="it"><head><meta charset="UTF-8">
        <title>Gestione Ristampe</title><style>
        body{{font-family:Arial;background:#f4f6f9;padding:20px}} .box{{max-width:700px;margin:auto;background:#fff;padding:20px;border-radius:8px}}
        .top{{display:flex;justify-content:space-between;align-items:center;margin-bottom:15px}}
        .btn-top{{background:#343a40;color:#fff;padding:8px 12px;border-radius:5px;text-decoration:none;border:none;cursor:pointer;font-weight:bold}}
        .alert{{background:#d4edda;color:#155724;padding:10px;border-radius:5px;margin-bottom:15px}}
        input{{width:100%;padding:8px;margin-bottom:15px;box-sizing:border-box}} table{{width:100%;border-collapse:collapse}}
        th,td{{padding:10px;border-bottom:1px solid #eee;text-align:left}} .actions{{display:flex;gap:8px;margin:0}}
        button{{border:none;padding:8px 12px;border-radius:5px;cursor:pointer;font-weight:bold}}
        .btn-ord{{background:#007bff;color:#fff}} .btn-ldv{{background:#28a745;color:#fff}} button:disabled{{background:#ddd;color:#888}}
        </style></head><body><div class="box"><div class="top"><h2>📦 Ristampa Ordini e LDV</h2>
        <div style="display:flex;gap:8px"><form method="POST" action="/controlla" style="margin:0"><button class="btn-top">⚡ Controlla Ora</button></form>
        <a href="/" class="btn-top">🔄 Aggiorna</a></div></div>{avviso_html}
        <input type="text" id="q" onkeyup="f()" placeholder="🔍 Cerca numero ordine...">
        <table id="t"><thead><tr><th>Ordine</th><th>Azioni</th></tr></thead>
        <tbody>{righe or '<tr><td colspan="2">Nessun ordine in archivio.</td></tr>'}</tbody></table></div>
        <script>function f(){{let v=document.getElementById("q").value.toUpperCase();for(let r of document.querySelectorAll("#t tbody tr"))r.style.display=r.innerText.toUpperCase().includes(v)?"":"none"}}</script>
        </body></html>"""

        self.send_response(200)
        self.send_header("Content-type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(pagina.encode("utf-8"))
    def do_POST(self):
        global ultimo_avviso
        if self.path == "/stampa":
            length = int(self.headers.get("Content-Length", 0))
            data = urllib.parse.parse_qs(self.rfile.read(length).decode("utf-8"))
            nome_file = os.path.basename(data.get("file", [""])[0])
            if print_pdf_file(os.path.join(ARCHIVE_DIR, nome_file)):
                ultimo_avviso = f"Ristampa inviata: {nome_file}"
            else:
                ultimo_avviso = f"Errore ristampa: {nome_file}"

        elif self.path == "/controlla":
            try:
                esegui_controllo()
                ultimo_avviso = "Controllo ordini completato."
            except Exception as e:
                ultimo_avviso = f"Errore: {e}"

        self.send_response(303)
        self.send_header("Location", "/")
        self.end_headers()

    def log_message(self, format, *args):
        pass


def esegui_controllo():
    s_headers = {"X-Shopify-Access-Token": get_shopify_token(), "Content-Type": "application/json"}
    orders = get_unprocessed_orders(s_headers)
    if orders:
        process_orders_browser(orders, s_headers)
    else:
        print("Nessun nuovo ordine.")


def main():
    if "--web" in sys.argv:
        server = HTTPServer(("0.0.0.0", 5000), WebDashboardHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        print("Pagina web attiva su: http://127.0.0.1:5000")
        while True:
            try:
                esegui_controllo()
            except Exception as e:
                print(f"Errore ciclo: {e}")
            time.sleep(60)
    else:
        esegui_controllo()


if __name__ == "__main__":
    main()
