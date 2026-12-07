import os, re, sys, html, json, base64, ctypes, subprocess, requests
from playwright.sync_api import sync_playwright

SHOPIFY_CLIENT_ID = os.environ["SHOPIFY_CLIENT_ID"]
SHOPIFY_CLIENT_SECRET = os.environ["SHOPIFY_CLIENT_SECRET"]
PRINTER_DDT = os.environ.get("PRINTER_DDT") or "Samsung M2020 Series (USB002)"
PRINTER_LDV = os.environ.get("PRINTER_LDV") or "Xprinter XP-420B"

BASE_SHOPIFY = base64.b64decode("aHR0cHM6Ly9taWFjYXJhbWlzcy5teXNob3BpZnkuY29t").decode()
BASE_SPEDISCI = base64.b64decode("aHR0cHM6Ly9hbmdlbC5zcGVkaXNjaS5vbmxpbmU=").decode()

SUMATRA_PATH = r"C:\Users\Utente\AppData\Local\SumatraPDF\SumatraPDF.exe"
EDGE_PATH = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
PROFILE_DIR = r"C:\actions-runner\spedisci_profilo"
ARCHIVE_DIR = os.path.join(os.path.expanduser("~"), "Desktop", "archivio_pdf")
os.makedirs(ARCHIVE_DIR, exist_ok=True)


def mostra_popup(testo):
    print(f"POPUP: {testo}")
    try:
        ctypes.windll.user32.MessageBoxTimeoutW(0, testo, "Gestione Spedizioni", 0x40 | 0x40000, 0, 6000)
    except Exception:
        pass


def get_token():
    r = requests.post(f"{BASE_SHOPIFY}/admin/oauth/access_token", data={
        "grant_type": "client_credentials",
        "client_id": SHOPIFY_CLIENT_ID,
        "client_secret": SHOPIFY_CLIENT_SECRET
    }, timeout=15)
    r.raise_for_status()
    return r.json()["access_token"]


def get_orders():
    r = requests.get(f"{BASE_SHOPIFY}/admin/api/2026-10/orders.json?status=any&limit=50",
                     headers={"X-Shopify-Access-Token": get_token()}, timeout=15)
    r.raise_for_status()
    return r.json().get("orders", [])
def evadi_ordine(oid_num, tracking="", corriere=""):
    h = {"X-Shopify-Access-Token": get_token(), "Content-Type": "application/json"}
    r = requests.get(f"{BASE_SHOPIFY}/admin/api/2025-01/orders/{oid_num}/fulfillment_orders.json", headers=h, timeout=15)
    for fo in r.json().get("fulfillment_orders", []):
        st = fo.get("status")
        if st == "on_hold":
            requests.post(f"{BASE_SHOPIFY}/admin/api/2025-01/fulfillment_orders/{fo['id']}/release_hold.json", headers=h, timeout=15)
            st = "open"
        if st in ("open", "in_progress", "scheduled"):
            payload = {"notify_customer": True, "line_items_by_fulfillment_order": [{"fulfillment_order_id": fo["id"]}]}
            if tracking:
                payload["tracking_info"] = {"number": tracking}
                if corriere:
                    payload["tracking_info"]["company"] = corriere
            res = requests.post(f"{BASE_SHOPIFY}/admin/api/2025-01/fulfillments.json", headers=h, json={"fulfillment": payload}, timeout=15)
            print(f"Evasione Shopify {oid_num} (Track: {tracking}): {res.status_code}")


def crea_e_stampa_ddt_dati(clean_id, canale, nome, ind, citta, tel, items):
    path = os.path.join(ARCHIVE_DIR, f"ordine_{clean_id}.pdf")
    html_path = os.path.join(ARCHIVE_DIR, f"ordine_{clean_id}.html")
    righe = "".join(f"<tr><td><b>{html.escape(str(q))}x</b></td><td>{html.escape(str(t))}</td></tr>" for q, t in items)
    doc = f"<html><body style='font-family:Arial;padding:20px'><h2>DOCUMENTO DI TRASPORTO ({html.escape(canale)}) - ORDINE #{html.escape(clean_id)}</h2><p><b>Destinatario:</b><br>{html.escape(nome)}<br>{html.escape(ind)}<br>{html.escape(citta)}<br>Tel: {html.escape(tel)}</p><table border='1' cellpadding='8' style='border-collapse:collapse;width:100%'><tr><th>Q.tà</th><th>Articolo</th></tr>{righe}</table></body></html>"
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(doc)
    subprocess.run([EDGE_PATH, "--headless", "--disable-gpu", f"--print-to-pdf={path}", html_path], check=False)
    if PRINTER_DDT and os.path.exists(path):
        subprocess.run([SUMATRA_PATH, "-print-to", PRINTER_DDT, "-silent", path], check=False)

def stampa_ddt_tiktok_seller(page, context, cid):
    ddt_pdf = os.path.join(ARCHIVE_DIR, f"ddt_tt_{cid}.pdf")
    if not os.path.exists(ddt_pdf):
        # Cerca sia in "Da spedire" che in "Spediti"
        for tab in ["to_ship", "shipped"]:
            page.goto(f"https://tiktok.com{tab}", wait_until="networkidle")
            page.wait_for_timeout(3000)
            if "login" in page.url:
                mostra_popup("TikTok Seller disconnesso: effettua il login nel profilo Edge del runner!")
                return

            riga = page.locator("tr", has_text=cid).first
            if riga.count() > 0:
                # Clicca sulla freccetta a destra del pulsante principale nella riga
                freccia = riga.locator("button").last
                freccia.click()
                page.wait_for_timeout(1000)

                voce_stampa = page.locator('text="Stampa documenti"').first
                if voce_stampa.count() > 0:
                    voce_stampa.click()
                    page.wait_for_timeout(2000)

                    # Nel modale "Stampa il documento", clicca sul pulsante "Stampa" e cattura il PDF
                    btn_stampa = page.locator('button:has-text("Stampa")').last
                    try:
                        with context.expect_page(timeout=15000) as nuova_pag_info:
                            btn_stampa.click()
                        pdf_page = nuova_pag_info.value
                        pdf_page.wait_for_load_state("networkidle", timeout=15000)
                        pdf_url = pdf_page.url
                        # Scarica il PDF usando i cookie della sessione del browser
                        resp = context.request.get(pdf_url)
                        if resp.status == 200:
                            with open(ddt_pdf, "wb") as f:
                                f.write(resp.body())
                        pdf_page.close()
                    except Exception:
                        # Fallback se TikTok lo scarica direttamente invece di aprirlo in una nuova scheda
                            pass
                break

    if os.path.exists(ddt_pdf) and PRINTER_DDT:
        subprocess.run([SUMATRA_PATH, "-print-to", PRINTER_DDT, "-silent", ddt_pdf], check=False)
    else:
        print(f"Attenzione: impossibile scaricare DDT TikTok Seller per {cid}")






def crea_e_stampa_ddt(order, clean_id):
    c = order.get("shipping_address") or order.get("billing_address") or {}
    nome = f"{c.get('first_name','')} {c.get('last_name','')}".strip()
    ind = f"{c.get('address1','')} {c.get('address2','')}".strip()
    citta = f"{c.get('zip','')} {c.get('city','')} ({c.get('province_code','')})".strip()
    tel = c.get("phone") or order.get("phone") or ""
    items = [(i.get("quantity", 1), i.get("title", "")) for i in order.get("line_items", [])]
    crea_e_stampa_ddt_dati(clean_id, "SHOPIFY", nome, ind, citta, tel, items)


def estrai_e_salva_tracking(ship_row, cid):
    testo_riga = ship_row.inner_text()
    m_track = re.search(r'\b([A-Z]{2}[0-9]{7,12}[A-Z]{0,2}|[0-9]{10,18})\b', testo_riga)
    if m_track:
        trk = m_track.group(1)
        if trk != cid:
            corr = next((c for c in ["Poste Italiane", "BRT", "GLS", "SDA", "DHL", "UPS", "FedEx", "InPost"] if c.lower() in testo_riga.lower()), "")
            with open(os.path.join(ARCHIVE_DIR, f"track_{cid}.txt"), "w", encoding="utf-8") as ft:
                ft.write(f"{trk}|{corr}")
            print(f"Tracking trovato per #{cid}: {trk} ({corr})")
            return trk, corr
    return "", ""
def parse_tiktok_row(row):
    txt = row.inner_text()
    m_id = re.search(r'\b(\d{15,22})\b', txt)
    cid = m_id.group(1) if m_id else ""
    m_dt = re.search(r'(\d{2}/\d{2}(?:\s+\d{2}:\d{2})?)', txt)
    data_str = m_dt.group(1) if m_dt else ""
    m_tot = re.search(r'(\d+[.,]\d{2}\s*€)', txt)
    tot_str = m_tot.group(1) if m_tot else ""

    tds = row.locator(":scope > td")
    dest_lines = []
    if tds.count() >= 4:
        dest_lines = [l.strip() for l in tds.nth(3).inner_text().splitlines() if l.strip()]
    nome = dest_lines[0] if len(dest_lines) > 0 else "Cliente TikTok"
    ind = dest_lines[1] if len(dest_lines) > 1 else ""
    citta = dest_lines[2] if len(dest_lines) > 2 else ""
    tel = dest_lines[3] if len(dest_lines) > 3 else ""

    items = []
    sub_trs = row.locator("table tbody tr")
    for k in range(sub_trs.count()):
        cells = sub_trs.nth(k).locator("td")
        if cells.count() >= 3:
            q = cells.nth(0).inner_text().strip() or "1"
            t = cells.nth(2).inner_text().strip()
            if t:
                items.append((q, t))
    if not items:
        items = [("1", "Articolo TikTok Shop")]

    cb = row.locator('input[type="checkbox"]').first
    cb_enabled = cb.count() > 0 and cb.is_enabled()
    trk, corr = estrai_e_salva_tracking(row, cid) if cid else ("", "")

    return {
        "id": cid, "canale": "TikTok", "cliente": nome, "indirizzo": ind,
        "citta": citta, "tel": tel, "totale": tot_str, "data": data_str,
        "items": items, "da_spedire": cb_enabled and not trk,
        "ldv_creata": (not cb_enabled) or bool(trk) or os.path.exists(os.path.join(ARCHIVE_DIR, f"ldv_{cid}.pdf")),
        "evaso": (not cb_enabled) or bool(trk), "tracking": trk, "corriere": corr
    }


def scarica_ldv_da_shippings(page, context, cid, cognome):
    ldv_path = os.path.join(ARCHIVE_DIR, f"ldv_{cid}.pdf")
    ship_f = page
    for f in page.frames:
        if f.locator("tr", has_text=cid).count() > 0 or (cognome and f.locator("tr", has_text=cognome).count() > 0):
            ship_f = f
            break
    ship_row = ship_f.locator("tr", has_text=cid).first
    if ship_row.count() == 0 and cognome:
        ship_row = ship_f.locator("tr", has_text=cognome).first
    if ship_row.count() == 0:
        print(f"Spedizione #{cid} non trovata in /shippings.")
        return False

    estrai_e_salva_tracking(ship_row, cid)
    print_btn = ship_row.locator('a[title*="Stampa" i], button[title*="Stampa" i], a:has-text("Stampa"), button:has-text("Stampa"), a[href*="label"], a[href*="pdf"], a[href*="print"]').first
    pdf_bytes = None
    try:
        with page.expect_download(timeout=8000) as dl_info:
            print_btn.click()
        with open(dl_info.value.path(), "rb") as f:
            pdf_bytes = f.read()
    except Exception:
        try:
            with context.expect_page(timeout=8000) as np_info:
                print_btn.click()
            pdf_pg = np_info.value
            pdf_pg.wait_for_load_state("networkidle")
            resp = context.request.get(pdf_pg.url)
            if resp.ok:
                pdf_bytes = resp.body()
            pdf_pg.close()
        except Exception as e:
            print(f"Errore download PDF #{cid}: {e}")

    if pdf_bytes:
        with open(ldv_path, "wb") as f_out:
            f_out.write(pdf_bytes)
        print(f"LDV salvata: {ldv_path}")
        return True
    return False
def elabora_tutto(orders_shopify, target_singolo=None):
    nuovi_shop = []
    if target_singolo and isinstance(target_singolo, dict):
        cid = target_singolo.get("name", "").replace("#", "").strip()
        if os.path.exists(os.path.join(ARCHIVE_DIR, f"ldv_{cid}.pdf")):
            mostra_popup(f"LDV già creata per l'ordine Shopify #{cid}. Avvio solo la ristampa!")
        else:
            nuovi_shop = [target_singolo]
    elif not target_singolo:
        nuovi_shop = [o for o in orders_shopify if not o.get("fulfillment_status") and not o.get("cancelled_at") and not os.path.exists(os.path.join(ARCHIVE_DIR, f"ldv_{o.get('name','').replace('#','').strip()}.pdf"))]

    tiktok_elaborati = []
    if os.path.exists(PROFILE_DIR):
        with sync_playwright() as p:
            context = p.chromium.launch_persistent_context(PROFILE_DIR, channel="chrome", headless=False, accept_downloads=True)
            page = context.pages[0] if context.pages else context.new_page()

            if nuovi_shop:
                page.goto(f"{BASE_SPEDISCI}/shopify", wait_until="networkidle")
                if "/login" in page.url:
                    mostra_popup("Spedisci.online disconnesso (sessione aperta altrove o 2FA scaduto)!")
                    context.close()
                    return []
                try:
                    page.wait_for_selector("tr:has-text('#')", timeout=15000)
                except Exception:
                    pass
                page.wait_for_timeout(2000)

                spuntati = 0
                for o in nuovi_shop:
                    cid = o.get("name", "").replace("#", "").strip()
                    cognome = ((o.get("shipping_address") or {}).get("last_name") or "").strip()
                    row = page.locator("tr", has_text=cid).first
                    if row.count() == 0 and cognome:
                        row = page.locator("tr", has_text=cognome).first
                    if row.count() > 0 and row.locator('input[type="checkbox"]').first.is_enabled():
                        row.locator('input[type="checkbox"]').first.check()
                        spuntati += 1

                if spuntati > 0:
                    btn = page.locator('button:has-text("Spedisci selezionati"), a:has-text("Spedisci selezionati")').first
                    if btn.count() > 0:
                        btn.click()
                        page.wait_for_timeout(3000)
                        conf = page.locator('button:has-text("Conferma"), button:has-text("Crea"), button:has-text("Sì"), button:has-text("Procedi")').first
                        if conf.count() > 0:
                            conf.click()
                        page.wait_for_timeout(7000)

                page.goto(f"{BASE_SPEDISCI}/shippings", wait_until="networkidle")
                page.wait_for_timeout(3000)
                for o in nuovi_shop:
                    cid = o.get("name", "").replace("#", "").strip()
                    cognome = ((o.get("shipping_address") or {}).get("last_name") or "").strip()
                    scarica_ldv_da_shippings(page, context, cid, cognome)

                    if not target_singolo or isinstance(target_singolo, str):
                        page.goto(f"{BASE_SPEDISCI}/tiktok", wait_until="networkidle")
                    if "/login" not in page.url:
                        imp_btn = page.locator('button:has-text("Importa"), a:has-text("Importa")').first
                    if imp_btn.count() > 0:
                        imp_btn.click()
                        page.wait_for_timeout(2000)
                        conf_imp = page.locator('.modal button:has-text("Importa"), .modal button:has-text("Conferma"), .swal2-confirm, button:has-text("Avvia"), button:has-text("Sincronizza")').first
                        if conf_imp.count() > 0 and conf_imp.is_visible():
                            conf_imp.click()
                            page.wait_for_timeout(8000)
                        try:
                            page.wait_for_load_state("networkidle", timeout=10000)
                        except Exception:
                            pass

                    page.wait_for_timeout(2000)

                    righe_tt = page.locator("table tbody tr").filter(has=page.locator('input[type="checkbox"]'))
                    da_spedire_tt = []
                    spuntati_tt = 0
                    for idx in range(righe_tt.count()):
                        r_el = righe_tt.nth(idx)
                        info = parse_tiktok_row(r_el)
                        if not info["id"]:
                            continue
                        if isinstance(target_singolo, str) and info["id"] != target_singolo:
                            continue
                        if isinstance(target_singolo, str) and info["id"] == target_singolo and not info["da_spedire"]:
                            mostra_popup(f"LDV già creata per l'ordine TikTok #{info['id']}. Avvio solo la ristampa!")
                            da_spedire_tt.append(info)
                        elif info["da_spedire"]:
                            r_el.locator('input[type="checkbox"]').first.check()
                            spuntati_tt += 1
                            da_spedire_tt.append(info)

                    if spuntati_tt > 0:
                        btn_tt = page.locator('button:has-text("Spedisci selezionati"), a:has-text("Spedisci selezionati")').first
                        if btn_tt.count() > 0:
                            btn_tt.click()
                            page.wait_for_timeout(3000)
                            conf_tt = page.locator('button:has-text("Conferma"), button:has-text("Crea"), button:has-text("Sì"), button:has-text("Procedi")').first
                            if conf_tt.count() > 0:
                                conf_tt.click()
                            page.wait_for_timeout(7000)

                    if da_spedire_tt:
                        page.goto(f"{BASE_SPEDISCI}/shippings", wait_until="networkidle")
                        page.wait_for_timeout(3000)
                        for info in da_spedire_tt:
                            cid = info["id"]
                            cognome = info["cliente"].split()[-1] if info["cliente"] else ""
                            if not os.path.exists(os.path.join(ARCHIVE_DIR, f"ldv_{cid}.pdf")):
                                scarica_ldv_da_shippings(page, context, cid, cognome)
                            ldv_p = os.path.join(ARCHIVE_DIR, f"ldv_{cid}.pdf")
                            if os.path.exists(ldv_p):
                                subprocess.run([SUMATRA_PATH, "-print-to", PRINTER_LDV, "-print-settings", "noscale,portrait", "-silent", ldv_p], check=False)
                            stampa_ddt_tiktok_seller(page, context, cid)
                            tiktok_elaborati.append(info)

            context.close()

    da_finalizzare_shop = [target_singolo] if (target_singolo and isinstance(target_singolo, dict)) else nuovi_shop
    for o in da_finalizzare_shop:
        cid = o.get("name", "").replace("#", "").strip()
        ldv_path = os.path.join(ARCHIVE_DIR, f"ldv_{cid}.pdf")
        if os.path.exists(ldv_path):
            subprocess.run([SUMATRA_PATH, "-print-to", PRINTER_LDV, "-print-settings", "noscale,portrait", "-silent", ldv_path], check=False)
        crea_e_stampa_ddt(o, cid)
        trk, corr = "", ""
        t_file = os.path.join(ARCHIVE_DIR, f"track_{cid}.txt")
        if os.path.exists(t_file):
            dati = open(t_file, encoding="utf-8").read().split("|")
            trk, corr = dati[0], (dati[1] if len(dati) > 1 else "")
        evadi_ordine(o["id"], trk, corr)

    return tiktok_elaborati


def aggiorna_stato_web(orders_shopify):
    gh_token = os.environ.get("GITHUB_TOKEN", "")
    if not gh_token:
        return

    lista_tt = []
    if os.path.exists(PROFILE_DIR):
        try:
            with sync_playwright() as p:
                context = p.chromium.launch_persistent_context(PROFILE_DIR, channel="msedge", headless=False)
                page = context.pages[0] if context.pages else context.new_page()
                page.goto(f"{BASE_SPEDISCI}/tiktok", wait_until="networkidle")
                if "/login" in page.url:
                    mostra_popup("Spedisci.online disconnesso: rinnova la sessione Edge per vedere TikTok!")
                else:
                    imp_btn = page.locator('button:has-text("Importa"), a:has-text("Importa")').first
                    if imp_btn.count() > 0:
                        imp_btn.click()
                        page.wait_for_timeout(2000)
                        conf_imp = page.locator('.modal button:has-text("Importa"), .modal button:has-text("Conferma"), .swal2-confirm, button:has-text("Avvia"), button:has-text("Sincronizza")').first
                        if conf_imp.count() > 0 and conf_imp.is_visible():
                            conf_imp.click()
                        page.wait_for_timeout(8000)
                        try:
                            page.wait_for_load_state("networkidle", timeout=10000)
                        except Exception:
                            pass
                    page.wait_for_timeout(2000)
                    righe_tt = page.locator("table tbody tr")
                    for idx in range(min(righe_tt.count(), 30)):
                        info = parse_tiktok_row(righe_tt.nth(idx))
                        if info["id"]:
                            tf = os.path.join(ARCHIVE_DIR, f"track_{info['id']}.txt")
                            if not info["tracking"] and os.path.exists(tf):
                                d = open(tf, encoding="utf-8").read().split("|")
                                info["tracking"], info["corriere"] = d[0], (d[1] if len(d) > 1 else "")
                            lista_tt.append(info)
                context.close()
        except Exception as e:
            print(f"Sync TikTok: {e}")

    lista_shop = []

def aggiorna_stato_web(orders_shopify):
    gh_token = os.environ.get("GITHUB_TOKEN", "")
    if not gh_token:
        return

    lista_tt = []
    if os.path.exists(PROFILE_DIR):
        try:
            with sync_playwright() as p:
                context = p.chromium.launch_persistent_context(PROFILE_DIR, channel="msedge", headless=False)
                page = context.pages[0] if context.pages else context.new_page()
                page.goto(f"{BASE_SPEDISCI}/tiktok", wait_until="networkidle")
                if "/login" in page.url:
                    mostra_popup("Spedisci.online disconnesso: rinnova la sessione Edge per vedere TikTok!")
                else:
                    imp_btn = page.locator('button:has-text("Importa")').first
                    if imp_btn.count() > 0:
                        imp_btn.click()
                        page.wait_for_timeout(4000)
                    try:
                        page.wait_for_selector("table tbody tr", timeout=12000)
                    except Exception:
                        pass
                    page.wait_for_timeout(2000)
                    righe_tt = page.locator("table tbody tr").filter(has=page.locator('input[type="checkbox"]'))
                    for idx in range(min(righe_tt.count(), 20)):
                        info = parse_tiktok_row(righe_tt.nth(idx))
                        if info["id"]:
                            tf = os.path.join(ARCHIVE_DIR, f"track_{info['id']}.txt")
                            if not info["tracking"] and os.path.exists(tf):
                                d = open(tf, encoding="utf-8").read().split("|")
                                info["tracking"], info["corriere"] = d[0], (d[1] if len(d) > 1 else "")
                            lista_tt.append(info)
                context.close()
        except Exception as e:
            print(f"Sync TikTok: {e}")

    lista_shop = []
    for o in orders_shopify[:20]:
        cid = o.get("name", "").replace("#", "").strip()
        c = o.get("shipping_address") or o.get("billing_address") or {}
        cli = f"{c.get('first_name','')} {c.get('last_name','')}".strip()
        ldv_ok = os.path.exists(os.path.join(ARCHIVE_DIR, f"ldv_{cid}.pdf"))
        trk, corr = "", ""
        tf = os.path.join(ARCHIVE_DIR, f"track_{cid}.txt")
        if os.path.exists(tf):
            dati = open(tf, encoding="utf-8").read().split("|")
            trk, corr = dati[0], (dati[1] if len(dati) > 1 else "")
        if not trk:
            for fl in o.get("fulfillments", []):
                if fl.get("tracking_number"):
                    trk = fl.get("tracking_number")
                    corr = fl.get("tracking_company") or ""
                    break
        lista_shop.append({
            "id": cid, "canale": "Shopify", "cliente": cli,
            "totale": f"{o.get('total_price','')} {o.get('currency','EUR')}",
            "data": (o.get("created_at") or "")[:10],
            "ldv_creata": ldv_ok or bool(trk),
            "evaso": o.get("fulfillment_status") == "fulfilled",
            "tracking": trk, "corriere": corr
        })

    api_url = base64.b64decode("aHR0cHM6Ly9hcGkuZ2l0aHViLmNvbS9yZXBvcy9Qcm9nZXR0by1waWxvdGEvc3BlZGlzY2kvY29udGVudHMvc3RhdG9fb3JkaW5pLmpzb24=").decode()
    hdr = {"Authorization": f"Bearer {gh_token}", "Accept": "application/vnd.github+json"}
    sha = None
    g = requests.get(api_url, headers=hdr, timeout=15)
    if g.status_code == 200:
        sha = g.json().get("sha")
    content_b64 = base64.b64encode(json.dumps({"orders": lista_tt + lista_shop}, ensure_ascii=False).encode("utf-8")).decode("utf-8")
    body = {"message": "Aggiorna stato ordini Shopify + TikTok", "content": content_b64}
    if sha:
        body["sha"] = sha
    requests.put(api_url, headers=hdr, json=body, timeout=15)


comando = sys.argv[1].strip() if len(sys.argv) > 1 else "nuovi"
orders = get_orders()

if comando == "aggiorna":
    aggiorna_stato_web(orders)
    print("Elenco Shopify + TikTok aggiornato.")
elif comando == "nuovi":
    elabora_tutto(orders, target_singolo=None)
    aggiorna_stato_web(get_orders())
    print("Elaborazione nuovi ordini completata.")
else:
    cid = comando.replace("#", "").strip()
    target_shop = next((o for o in orders if o.get("name", "").replace("#", "").strip() == cid), None)
    if target_shop:
        elabora_tutto(orders, target_singolo=target_shop)
    else:
        elabora_tutto(orders, target_singolo=cid)
    aggiorna_stato_web(get_orders())
    print(f"Ordine #{cid} completato.")
