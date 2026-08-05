"""
Velma Q-I Migration Checker
----------------------------
For each row where M = "Launched" and S is empty:
  1. Load the hotel website
  2. Auto-accept cookie consent banner
  3. Wait for QuickText widget network signals
  4. Detect new widget (cdn-next.quicktext.im) vs old (cdn.quicktext.im DOM tag)
  5. Verify license via cdn.quinta.im/config/ response code
  6. Write result to column S

Classification:
  OK                   – new widget confirmed + config API healthy
  KO broken license ID – new script present but config API returned 4xx
  KO wrong license ID  – only old widget script tag detected
  KO duplicate script  – both old and new detected (note for cleanup)
  S left empty         – page load timeout (retried next run)
"""

import asyncio
import sys
import logging
import re
import email.utils
import datetime as _dt
import urllib.request
from pathlib import Path
from collections import Counter
from datetime import datetime

import gspread
from google.oauth2.service_account import Credentials
from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeout
from playwright_stealth import Stealth


def _patch_google_clock():
    """Correct JWT clock skew without admin rights by comparing to Google server time."""
    try:
        import google.auth._helpers as _gh
        with urllib.request.urlopen("https://google.com", timeout=5) as resp:
            date_str = resp.headers.get("Date", "")
        server_ts = email.utils.parsedate_to_datetime(date_str).timestamp()
        local_ts  = _dt.datetime.now(_dt.timezone.utc).timestamp()
        offset    = round(server_ts - local_ts)
        if abs(offset) > 3:
            _orig = _gh.utcnow
            _gh.utcnow = lambda: _orig() + _dt.timedelta(seconds=offset)
            print(f"[clock] Skew {offset:+d}s — JWT time patched")
    except Exception:
        pass


# ---------------------------------------------------------------------------
# CONFIG
# ---------------------------------------------------------------------------
SHEET_ID     = "1pIM7gmceRA1s-kJcBSuGuo99Jx-78EpF5diFgPyHYKo"
SHEET_GID    = 1032348773

COL_HOTEL    = 1
COL_M_STATUS = 14   # N  (Status Q-I/New widget) — col E "Launch" inserted 28 Jul 2026
COL_P_BATCH  = 17   # Q  (Batch number)
COL_S_STATUS = 20   # T  (CS Status) ← we write here
COL_U_URL    = 22   # V  (URL)

CONCURRENCY    = 4        # parallel browsers
PAGE_TIMEOUT   = 60_000   # ms – page load hard limit
COOKIE_WAIT    = 2_500    # ms – wait for cookie banner to appear
POST_COOKIE    = 1_500    # ms – settle time after cookie click
WIDGET_TIMEOUT = 45       # seconds – max wait for widget script detection
CONFIG_EXTRA   = 3_000    # ms – extra buffer if script detected but no config yet

STATUS_OK             = "OK"
STATUS_KO_BROKEN      = "KO broken license ID"
STATUS_KO_WRONG       = "KO wrong license ID"
STATUS_KO_DUPLICATE   = "KO duplicate script"
STATUS_CHECK_MANUALLY = "check manually"
STATUS_NO_WIDGET      = "__no_widget__"   # internal – never written to sheet

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive.readonly",
]

# ---------------------------------------------------------------------------
# GOOGLE SHEETS
# ---------------------------------------------------------------------------

def connect_sheet(creds_path: str):
    creds = Credentials.from_service_account_file(creds_path, scopes=SCOPES)
    gc    = gspread.authorize(creds)
    return gc.open_by_key(SHEET_ID).get_worksheet_by_id(SHEET_GID)


def read_targets(ws, batch: str = None) -> list:
    rows = ws.get_all_values()
    out  = []
    for i, row in enumerate(rows[1:], start=2):
        while len(row) < COL_U_URL:
            row.append("")
        if (row[COL_M_STATUS-1].strip() == "Launched"
                and row[COL_S_STATUS-1].strip() == ""
                and row[COL_U_URL-1].strip()):
            if batch is not None:
                cell_batch = row[COL_P_BATCH-1].strip() if len(row) >= COL_P_BATCH else ""
                if cell_batch != str(batch):
                    continue
            out.append({"row":   i,
                        "hotel": row[COL_HOTEL-1].strip(),
                        "url":   row[COL_U_URL-1].strip()})
    return out


def write_results(ws, results: list) -> None:
    col_letter = chr(ord('A') + COL_S_STATUS - 1)  # e.g. COL_S_STATUS=20 → 'T'
    updates = [
        {"range": "{}{}".format(col_letter, r["row"]), "values": [[r["status"]]]}
        for r in results if r["status"] != STATUS_NO_WIDGET
    ]
    if updates:
        ws.batch_update(updates, value_input_option="USER_ENTERED")
        log.info("Wrote %d result(s) to column %s", len(updates), col_letter)
    skipped = len(results) - len(updates)
    if skipped:
        log.info("Left %d row(s) untouched (page timeout – will retry)", skipped)


# ---------------------------------------------------------------------------
# COOKIE CONSENT  (20+ frameworks, multilingual)
# ---------------------------------------------------------------------------

_COOKIE_SELECTORS = [
    "#onetrust-accept-btn-handler", "button.onetrust-accept-btn-handler",
    "#accept-recommended-btn-handler",
    "#CybotCookiebotDialogBodyButtonAccept",
    "#CybotCookiebotDialogBodyLevelButtonLevelOptinAllowAll",
    "a#CybotCookiebotDialogBodyButtonAccept",
    ".cky-btn-accept", "#cky-btn-accept",
    "#didomi-notice-agree-button", "button#didomi-notice-agree-button",
    "#axeptio_btn_acceptAll", ".axeptio_btn_acceptAll",
    "#BorlabsCookieBtn", ".borlabs-cookie-btn-accept-all",
    "#coiAcceptBtn", ".coi-banner__accept",
    "[data-testid='uc-accept-all-button']",
    ".trustarc-agree-btn", "#truste-consent-button", "a.call",
    ".osano-cm-accept-all", "button.osano-cm-button--type_accept",
    ".qc-cmp2-summary-buttons button:first-child",
    ".iubenda-cs-accept-btn", "#iubFooterBtn", "a.iubenda-cs-btn-accept",
    "#cookiescript_accept", ".cookiescript_accept",
    ".cm-btn-accept-all",
    ".cc-compliance .cc-btn.cc-allow", ".cmplz-btn.cmplz-accept", "#cmplz-accept",
    "#moove_gdpr_popup_cookie_info_bar .moove-gdpr-info-bar-btn",
    "#cookie-notice .cn-set-cookie",
    ".rbb-consent-accept-all",
    "#miAcceptCookies", ".mi-accept-cookies",
    ".e-cookie-bar__accept",
    "[id='accept-cookies']", "[id='acceptCookies']", "[id='cookie-accept']",
    "[id='cookies-accept']", "[id='accept_cookies']",
    "button[aria-label*='accept' i]", "button[aria-label*='agree' i]",
]

_ACCEPT_TEXTS = [
    "Accept all cookies", "Accept all", "Accept All", "Accept & Close",
    "Allow all cookies", "Allow all", "Allow All", "I agree", "I Accept",
    "Agree to all", "OK, I agree", "Got it", "OK",
    "Tout accepter", "Accepter tout", "Accepter tous", "J'accepte", "D'accord",
    "Aceptar todo", "Aceptar todas", "Aceptar todas las cookies", "Acepto",
    "Aceitar tudo", "Aceitar todos", "Aceitar",
    "Alle akzeptieren", "Alle Cookies akzeptieren", "Zustimmen",
    "Alles accepteren", "Alle cookies accepteren",
    "Accetta tutto", "Accetta tutti",
]


async def accept_cookies(page) -> bool:
    for sel in _COOKIE_SELECTORS:
        try:
            btn = await page.query_selector(sel)
            if btn and await btn.is_visible():
                await btn.click(timeout=3000)
                return True
        except Exception:
            continue

    for text in _ACCEPT_TEXTS:
        try:
            loc = page.get_by_role("button", name=re.compile(re.escape(text), re.I))
            if await loc.count() > 0 and await loc.first.is_visible():
                await loc.first.click(timeout=3000)
                return True
        except Exception:
            continue

    try:
        accepted = await page.evaluate("""() => {
            const CK = ['cookie','consent','gdpr','privacy','banner','notice',
                        'cookiebanner','cookiebar','cookiepopup'];
            const BK = ['accept','agree','allow','ok','got it','akzeptier',
                        'accepter','aceptar','aceitar','accetta','accepteren'];
            function vis(el) {
                if (!el) return false;
                const r = el.getBoundingClientRect();
                if (!r.width || !r.height) return false;
                const s = window.getComputedStyle(el);
                return s.display!=='none' && s.visibility!=='hidden' && s.opacity!=='0';
            }
            function inCK(el) {
                let n = el;
                for (let i=0; i<10; i++) {
                    if (!n) return false;
                    const sig = ((n.id||'')+' '+(n.className||'')).toLowerCase();
                    if (CK.some(k=>sig.includes(k))) return true;
                    n = n.parentElement;
                }
                return false;
            }
            for (const btn of document.querySelectorAll(
                    'button,[role="button"],a.btn,a.button,input[type="submit"]')) {
                if (!vis(btn)) continue;
                const txt = (btn.textContent||btn.value||'').trim().toLowerCase();
                if (txt.length>50 || !BK.some(k=>txt.includes(k)) || !inCK(btn)) continue;
                btn.click(); return true;
            }
            return false;
        }""")
        if accepted:
            return True
    except Exception:
        pass

    return False


# ---------------------------------------------------------------------------
# MAIN CHECK FUNCTION
# ---------------------------------------------------------------------------

async def check_hotel(target: dict, sem: asyncio.Semaphore, pw) -> dict:
    url   = target["url"]
    hotel = target["hotel"]
    row   = target["row"]

    async with sem:
        browser = await pw.chromium.launch(
            headless=True,
            channel="chrome",   # real Chrome — required for snippets.quicktext.im to load
            args=[
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--disable-background-timer-throttling",
                "--disable-backgrounding-occluded-windows",
                "--disable-renderer-backgrounding",
                "--disable-blink-features=AutomationControlled",
            ]
        )
        ctx = await browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1440, "height": 900},
            locale="en-US",
            timezone_id="Europe/Paris",
            extra_http_headers={
                "Accept-Language": "en-US,en;q=0.9",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            },
        )
        page = await ctx.new_page()
        # Hide webdriver flag — some widget scripts check navigator.webdriver
        await ctx.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
        await Stealth().apply_stealth_async(page)

        # ── MutationObserver injected before page load ─────────────────────
        # Watches for <script src="..."> insertions at any point (static HTML,
        # GTM, lazy-loaders). More reliable than a one-shot DOM scan at the end.
        await page.add_init_script("""
            window.__velma_new = false;
            window.__velma_old = false;
            new MutationObserver(function(mutations) {
                mutations.forEach(function(m) {
                    m.addedNodes.forEach(function(n) {
                        if (n.tagName === 'SCRIPT' && n.src) {
                            var s = n.src.toLowerCase();
                            if (s.indexOf('cdn-next.quicktext.im') !== -1)
                                window.__velma_new = true;
                            else if (s.indexOf('cdn.quicktext.im') !== -1)
                                window.__velma_old = true;
                        }
                    });
                });
            }).observe(document.documentElement, {childList: true, subtree: true});
        """)

        # ── Network signals ────────────────────────────────────────────────
        net_new_qt  = []   # cdn-next.quicktext.im  → new widget (network)
        net_snippets = []  # snippets.quicktext.im  → new Q-I chat active
        net_old_qt  = []   # cdn.quicktext.im (no -next) → old widget (network)
        net_qi_ok   = []   # cdn.quinta.im/config/  2xx → license valid
        net_qi_err  = []   # cdn.quinta.im/config/  4xx → broken license
        console_new = []   # console.log "Quinta" → new Q-I widget (even via old CDN URL)

        def on_request(req):
            url_l = req.url.lower()
            if "cdn-next.quicktext.im" in url_l:
                net_new_qt.append(req.url)
            elif "snippets.quicktext.im" in url_l:
                net_snippets.append(req.url)
            elif "cdn.quicktext.im" in url_l:
                net_old_qt.append(req.url)

        def on_response(resp):
            if "cdn.quinta.im/config/" in resp.url.lower():
                if resp.status < 400:
                    net_qi_ok.append(resp.url)
                else:
                    net_qi_err.append(resp.url)

        def on_console(msg):
            # New Q-I widget always logs "Quinta" to console on load
            if "quinta" in msg.text.lower():
                console_new.append(msg.text)

        page.on("request",  on_request)
        page.on("response", on_response)
        page.on("console",  on_console)
        # ──────────────────────────────────────────────────────────────────

        # ── Normalise URL ─────────────────────────────────────────────────
        if url and not url.startswith(("http://", "https://")):
            url = "https://" + url
        if not url or "/" not in url:
            log.error("[%s] Invalid URL in sheet: %r — skipping", hotel, url)
            return {"row": row, "hotel": hotel, "url": url, "status": STATUS_NO_WIDGET}

        status = STATUS_NO_WIDGET
        try:
            await page.goto(url, timeout=PAGE_TIMEOUT, wait_until="domcontentloaded")

            # ── Step 1: Accept cookies ────────────────────────────────────
            await page.wait_for_timeout(COOKIE_WAIT)
            if await accept_cookies(page):
                log.info("[%s] Cookie banner accepted", hotel)
            await page.wait_for_timeout(POST_COOKIE)
            # Simulate human interaction — scroll + mouse move to trigger lazy widgets
            try:
                await page.evaluate("window.scrollTo(0, 300)")
                await page.wait_for_timeout(400)
                await page.mouse.move(300, 400)
                await page.evaluate("window.scrollTo(0, 600)")
                await page.wait_for_timeout(400)
                await page.mouse.move(600, 500)
                await page.evaluate("window.scrollTo(0, 900)")
                await page.wait_for_timeout(400)
                await page.mouse.move(400, 600)
                await page.evaluate("window.scrollTo(0, 200)")
                await page.wait_for_timeout(400)
                await page.mouse.move(200, 300)
            except Exception:
                pass

            # ── Step 2: Smart wait ────────────────────────────────────────
            # Poll every 500ms for any new-widget signal.
            # Exit as soon as one fires — never on config alone.
            for _ in range(WIDGET_TIMEOUT * 2):
                if net_new_qt:    # network: cdn-next.quicktext.im
                    break
                if net_snippets:  # network: snippets.quicktext.im → Q-I chat active
                    break
                if console_new:   # console: widget logged "Quinta"
                    break
                try:
                    if await page.evaluate("() => window.__velma_new || false"):
                        break  # MutationObserver confirmed new script tag
                except Exception:
                    pass
                await asyncio.sleep(0.5)

            # Give config a moment to respond after new script detected
            if (net_new_qt or True) and not (net_qi_ok or net_qi_err):
                # always give a small buffer — config may arrive slightly after script
                await page.wait_for_timeout(CONFIG_EXTRA)

            # ── Step 3: Collect all signals ───────────────────────────────
            # DOM scan as final fallback (catches static <script> tags)
            try:
                scripts = await page.evaluate(
                    "() => Array.from(document.querySelectorAll('script[src]')).map(s=>s.src)"
                )
                dom_new = any("cdn-next.quicktext.im" in s.lower() for s in scripts)
                dom_old = any("cdn.quicktext.im" in s.lower() and "cdn-next" not in s.lower()
                              for s in scripts)
            except Exception:
                dom_new = dom_old = False

            # MutationObserver signals (dynamic scripts via GTM etc.)
            try:
                mo_new = await page.evaluate("() => window.__velma_new || false")
                mo_old = await page.evaluate("() => window.__velma_old || false")
            except Exception:
                mo_new = mo_old = False

            # Combine all five sources
            has_new = bool(net_new_qt or dom_new or mo_new or console_new or net_snippets)
            # net_old_qt only counts when no new-widget signal is present — new widget
            # also loads sub-resources from cdn.quicktext.im
            has_old = bool(dom_old or mo_old or (net_old_qt and not has_new))

            log.info("[%s] new=%s(net=%s snip=%s dom=%s mo=%s console=%s) old=%s(net=%s dom=%s mo=%s) qi_ok=%s qi_err=%s",
                     hotel, has_new, bool(net_new_qt), bool(net_snippets), dom_new, mo_new, bool(console_new),
                     has_old, bool(net_old_qt), dom_old, mo_old,
                     bool(net_qi_ok), bool(net_qi_err))

            # ── Step 4: Classify ──────────────────────────────────────────
            if not has_new and not has_old:
                log.warning("[%s] No QuickText detected -> KO broken license ID", hotel)
                status = STATUS_KO_BROKEN

            elif has_old and not has_new:
                # Ambiguous case: CDN loaded via network but no script tag in DOM/MO.
                # Could be new Q-I widget on a heavily bot-resistant page (headless blocked).
                # Old widget loaded by GTM WOULD appear in MutationObserver — if it doesn't,
                # the signal source is unknown and needs a human eye.
                if net_old_qt and not dom_old and not mo_old:
                    log.warning("[%s] cdn.quicktext.im network-only (no DOM/MO trace) -> check manually", hotel)
                    status = STATUS_CHECK_MANUALLY
                else:
                    log.warning("[%s] Old widget only -> KO wrong license ID", hotel)
                    status = STATUS_KO_WRONG

            elif has_new and has_old:
                # Both scripts active — duplicate situation, needs cleanup
                log.warning("[%s] Duplicate scripts (old + new) -> KO duplicate script", hotel)
                status = STATUS_KO_DUPLICATE

            else:  # has_new only
                if net_qi_err and not net_qi_ok:
                    log.warning("[%s] Config API 4xx -> KO broken license ID", hotel)
                    status = STATUS_KO_BROKEN
                else:
                    log.info("[%s] New widget OK", hotel)
                    status = STATUS_OK

        except PlaywrightTimeout:
            log.warning("[%s] Page load timeout -> skipped (retry next run)", hotel)
            status = STATUS_NO_WIDGET
        except Exception as exc:
            log.error("[%s] Error: %s", hotel, exc)
            status = STATUS_NO_WIDGET
        finally:
            await browser.close()

        log.info("[%s] -> %s", hotel, status)
        return {"row": row, "hotel": hotel, "url": url, "status": status}


# ---------------------------------------------------------------------------
# ORCHESTRATION
# ---------------------------------------------------------------------------

async def run_all(targets: list) -> list:
    sem = asyncio.Semaphore(CONCURRENCY)
    async with async_playwright() as pw:
        return await asyncio.gather(*[check_hotel(t, sem, pw) for t in targets])


# ---------------------------------------------------------------------------
# HISTORY  (shared by main run and recheck)
# ---------------------------------------------------------------------------

def append_history(script_dir: Path, results: list) -> None:
    """Append one row per hotel to history.csv with full date+time."""
    history_path = script_dir / "history.csv"
    write_header  = not history_path.exists()
    run_ts = datetime.now().strftime("%Y-%m-%d %H:%M")
    with open(history_path, "a", encoding="utf-8-sig") as f:
        if write_header:
            f.write("datetime,hotel,url,status\n")
        for r in results:
            status = r["status"] if r["status"] != STATUS_NO_WIDGET else "skipped"
            url    = r.get("url", "").replace(",", "%2C")
            hotel  = r.get("hotel", "").replace(",", " ")
            f.write(f'{run_ts},{hotel},{url},{status}\n')
    log.info("History appended (%d row(s))", len(results))


# ---------------------------------------------------------------------------
# ENTRY POINT
# ---------------------------------------------------------------------------

def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=None,
                        help="Process only the first N pending rows")
    parser.add_argument("--batch", type=str, default=None,
                        help="Only process rows where column P (Batch) equals this value")
    args_cli = parser.parse_args()

    script_dir = Path(__file__).parent
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s  %(levelname)-8s  %(message)s",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(
                str(script_dir / "run_{}.log".format(
                    datetime.now().strftime("%Y%m%d_%H%M"))),
                encoding="utf-8"),
        ],
    )
    creds_path = script_dir / "service_account.json"
    if not creds_path.exists():
        print("ERROR: service_account.json not found.")
        sys.exit(1)

    log.info("Velma Q-I Checker starting")
    _patch_google_clock()
    ws      = connect_sheet(str(creds_path))
    targets = read_targets(ws, batch=args_cli.batch)
    if args_cli.limit:
        targets = targets[:args_cli.limit]
    log.info("Found %d row(s) to check", len(targets))

    if not targets:
        log.info("Nothing to do.")
        return

    results = asyncio.run(run_all(targets))
    write_results(ws, results)

    counts = Counter(r["status"] for r in results)
    log.info("Summary:")
    for s, n in sorted(counts.items()):
        log.info("  %s: %d", s if s != STATUS_NO_WIDGET else "Skipped (timeout)", n)

    # ── Append to history.csv ────────────────────────────────────────────
    append_history(script_dir, results)

    # ── Fetch Q-BI dashboard status from Dataverse ───────────────────────────
    qi_dashboard = None
    try:
        from dataverse_client import get_connectivity_data, lookup_qi
        dv_data = get_connectivity_data()
        qi_dashboard = {
            r["hotel"]: lookup_qi(r["hotel"], r.get("url", ""), dv_data)
            for r in results
        }
        matched = sum(1 for v in qi_dashboard.values() if v is not None)
        log.info("Q-BI: matched %d/%d hotels from Dataverse", matched, len(results))
    except Exception as exc:
        log.warning("Q-BI Dataverse fetch failed (alert will send without it): %s", exc)

    try:
        from teams_alert import send_teams_alert
        send_teams_alert(results, qi_dashboard=qi_dashboard)
    except Exception as exc:
        log.warning("Teams alert failed: %s", exc)

    log.info("Done.")


log = logging.getLogger("velma_checker")

if __name__ == "__main__":
    main()
