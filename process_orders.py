import os
import html
import subprocess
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
    subprocess.run([SUMATRA_PATH, "-print-to", PRINTER_NAME, "-silent", file_path], check=True)
    print(f"Stampato: {os.path.basename(file_path)}")
    return True


def generate_order_pdf(browser, order, clean_order):
    order_pdf_path = os.path.join(ARCHIVE_DIR, f"ordine_{clean_order}.pdf")
    if os.path.exists(order_pdf_path):
        return order_pdf_path
    c = order.get("shipping_address") or order.get("billing_address") or {}
    nome = html.escape(f"{c.get('first_name', '')} {c.get('last_name', '')}".strip())
    ind = html.escape(f"{c.get('address1', '')} {c.get('address2', '')}".strip())
    citta = html.escape(f"{c.get('zip', '')} {c.get('city', '')} ({c.get('province_code', '')})".strip())
    tel = html.escape(c.get("phone") or order.get("phone") or "")
    righe = "".join(f"<tr><td><b>{i.get('quantity', 1)}x</b></td><td>{html.escape(i.get('title', ''))}</td></tr>" for i in order.get("line_items", []))
    doc = f"<html><body style='font-family:Arial;font-size:12px'><h2>ORDINE #{html.escape(clean_order)}</h2><p><b>{nome}</b><br>{ind}<br>{citta}<br>Tel: {tel}</p><table width='100%'>{righe}</table></body></html>"
    page = browser.new_page()
    page.set_content(doc)
    page.pdf(path=order_pdf_path, width="100mm", height="150mm")
    page.close()
    return order_pdf_path


def get_shopify_token():
    res = requests.post(f"https://{SHOPIFY_SHOP}/admin/oauth/access_token", data={
        "grant_type": "client_credentials", "client_id": SHOPIFY_CLIENT_ID, "client_secret": SHOPIFY_CLIENT_SECRET
    }, timeout=20)
    res.raise_for_status()
    return res.json()["access_token"]


def get_unprocessed_orders(headers):
    url = f"https://{SHOPIFY_SHOP}/admin/api/2026-10/orders.json?status=open&financial_status=paid&fulfillment_status=unfulfilled"
    res = requests.get(url, headers=headers, timeout=20)
    res.raise_for_status()
    return [o for o in res.json().get("orders", []) if "etichetta_stampata" not in o.get("tags", "")]


def tag_order(headers, order):
    new_tags = f"{order.get('tags', '')}, etichetta_stampata".strip(", ")
    requests.put(f"https://{SHOPIFY_SHOP}/admin/api/2026-10/orders/{order['id']}.json", headers=headers, json={"order": {"id": order["id"], "tags": new_tags}}, timeout=20).raise_for_status()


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
                btn = next((f.locator('text="Spedisci selezionati"').first for f in [page] + page.frames if f.locator('text="Spedisci selezionati"').count() > 0), None)
                if btn:
                    btn.click()
                    page.wait_for_timeout(6000)
            page.goto(f"{base_url}/shippings", wait_until="networkidle")
            page.wait_for_timeout(5000)
            target_frame = next((f for f in page.frames if f.locator(f"text={clean_order}").count() > 0), page)
            ship_row = target_frame.locator("tr", has_text=clean_order).first
            if ship_row.count() == 0:
                continue
            ship_row.locator('input[type="checkbox"]').first.check()
            page.wait_for_timeout(1000)
            stampa_btn = target_frame.locator('button:has-text("Stampa PDF"):visible, a:has-text("Stampa PDF"):visible').first
            ldv_pdf_path = os.path.join(ARCHIVE_DIR, f"ldv_{clean_order}.pdf")
            with page.expect_download(timeout=15000) as download_info:
                stampa_btn.click()
            download_info.value.save_as(ldv_pdf_path)
            print_pdf_file(order_pdf_path)
            print_pdf_file(ldv_pdf_path)
            tag_order(s_headers, order)
        browser.close()


def main():
    s_headers = {"X-Shopify-Access-Token": get_shopify_token(), "Content-Type": "application/json"}
    orders = get_unprocessed_orders(s_headers)
    if orders:
        process_orders_browser(orders, s_headers)
    else:
        print("Nessun nuovo ordine.")


if __name__ == "__main__":
    main()
