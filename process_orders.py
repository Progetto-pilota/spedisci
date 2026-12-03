import os
import tempfile
import subprocess
import requests
from playwright.sync_api import sync_playwright

# Configurazione negozio e stampante
SHOPIFY_SHOP = "miacaramiss.myshopify.com"

SHOPIFY_CLIENT_ID = os.environ.get("SHOPIFY_CLIENT_ID", "")
SHOPIFY_CLIENT_SECRET = os.environ.get("SHOPIFY_CLIENT_SECRET", "")

SPEDISCI_SUBDOMAIN = "angel"
SPEDISCI_USER = os.environ.get("SPEDISCI_USER", "")
SPEDISCI_PASS = os.environ.get("SPEDISCI_PASS", "")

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


def login_spedisci(page):
    base_url = f"https://{SPEDISCI_SUBDOMAIN}.spedisci.online"
    page.goto(f"{base_url}/login", wait_until="networkidle")
    if "/login" in page.url:
        page.locator('input[type="text"], input[type="email"], input[name*="user"], input[name*="email"]').first.fill(SPEDISCI_USER)
        page.locator('input[type="password"]').first.fill(SPEDISCI_PASS)
        page.locator('button[type="submit"], input[type="submit"]').first.click()
        page.wait_for_load_state("networkidle")
    print("Login effettuato su Spedisci.online")


def process_orders_browser(orders, s_headers):
    base_url = f"https://{SPEDISCI_SUBDOMAIN}.spedisci.online"
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(storage_state=r"C:\actions-runner\spedisci_auth.json", accept_downloads=True)

        page = context.new_page()

        login_spedisci(page)

        for order in orders:
            order_name = order.get("name", "") # es. "#1028"
            print(f"Elaborazione ordine {order_name} via browser...")



        # Se la sessione è scaduta e si trova su /login, accede automaticamente con i Secrets
        page.goto(f"{base_url}/shippings", wait_until="networkidle")
        if "/login" in page.url:
            page.fill('input[type="email"], input[name="email"]', os.environ["SPEDISCI_USER"])
            page.fill('input[type="password"], input[name="password"]', os.environ["SPEDISCI_PASS"])
            page.click('button[type="submit"]')
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(3000)



            clean_order = order_name.replace("#", "").strip()

            # 1. Vai su Ordini da Shopify (se l'ordine è ancora da importare/spedire)
            page.goto(f"{base_url}/shopify", wait_until="networkidle")
            page.wait_for_timeout(4000)

            row = page.locator("tr", has_text=order_name).first
            if row.count() > 0:
                # Spunta la checkbox della riga e clicca "Spedisci selezionati"
                row.locator('input[type="checkbox"]').first.check()
                page.get_by_role("button", name="Spedisci selezionati").click()
                page.wait_for_timeout(6000)

                      # 2. Vai nell'elenco Spedizioni (/shippings) per scaricare il PDF
            page.goto(f"{base_url}/shippings", wait_until="networkidle")
            page.wait_for_timeout(4000)


            print("URL Spedizioni:", page.url)
            target_frame = page
            for f in page.frames:
                if f.locator(f"text={clean_order}").count() > 0:
                    target_frame = f
                    break

            ship_row = target_frame.locator("tr", has_text=clean_order).first
            if ship_row.count() == 0:
                print("Testo Spedizioni:", page.inner_text("body")[:300].replace("\n", " "))
                print(f"Spedizione per {order_name} non trovata né su Shopify né in Spedizioni, riproverò al prossimo ciclo.")
                continue


            


           
            # Spunta la checkbox della riga e clicca "Spedisci selezionati"
            row.locator('input[type="checkbox"]').first.check()
            page.get_by_role("button", name="Spedisci selezionati").click()
            page.wait_for_timeout(4000)

            # 2. nell'elenco Spedizioni per scaricare il PDF
            page.goto(f"{base_url}/spedizioni", wait_until="networkidle")
            page.wait_for_timeout(2000)

            ship_row = page.locator("tr", has_text=order_name).first
            if ship_row.count() == 0:
                print(f"Spedizione per {order_name} non trovata in elenco Spedizioni.")
                continue

            # Cerca il pulsante/link di stampa nella riga
            print_btn = ship_row.locator('a[title*="Stampa" i], button[title*="Stampa" i], a:has-text("Stampa"), button:has-text("Stampa"), a[href*="label"], a[href*="pdf"], a[href*="print"]').first

            pdf_bytes = None
            try:
                with page.expect_download(timeout=8000) as download_info:
                    print_btn.click()
                download = download_info.value
                with open(download.path(), "rb") as f:
                    pdf_bytes = f.read()
            except Exception:
                # Se invece del download diretto apre una nuova scheda con il PDF
                with context.expect_page(timeout=8000) as new_page_info:
                    print_btn.click()
                pdf_page = new_page_info.value
                pdf_page.wait_for_load_state("networkidle")
                resp = context.request.get(pdf_page.url)
                if resp.ok:
                    pdf_bytes = resp.body()
                pdf_page.close()

            if pdf_bytes:
                print_local(pdf_bytes)
                tag_order(s_headers, order)
            else:
                print(f"Impossibile scaricare il PDF per {order_name}")

        browser.close()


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
    process_orders_browser(orders, s_headers)


if __name__ == "__main__":
    main()
