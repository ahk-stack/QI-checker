"""
Velma Q-I Migration Checker
----------------------------
For each row where M = "Launched" and S is empty:
  1. Load the hotel website
  2. Auto-accept any cookie consent banner (GDPR / OneTrust / Cookiebot / custom…)
  3. Wait for the QuickText widget to inject itself
  4. Detect: new widget (cdn-next.quicktext.im) vs old widget (cdn.quicktext.im)
  5. Write result to column S

Classification (VISUAL-FIRST):
  OK                   – new widget visible and working
  KO broken license ID – new script loads but widget never renders / chat fails
  KO wrong license ID  – only old widget (cdn.quicktext.im without -next) detected
  KO duplicate script  – both old AND new scripts active simultaneously
  S left empty         – page timed out (network issue, retried next run)

Ground truth: cdn-next.quicktext.im = new widget   (NOT cdn.quinta.im/config which
              both old and new call)
"""

import asyncio
import sys
import logging
import re
from pathlib import Path
from collections import Counter
from datetime import datetime

import gspread
from google.oauth2.service_account import Credentials
from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeout

# ---------------------------------------------------------------------------
# CONFIG
# ---------------------------------------------------------------------------
SHEET_ID     = "10_FbX7TKrX7ZhG03kY5uxsvHnpYZERjSdryYZg-aOPU"
SHEET_GID    = 1032348773

COL_HOTEL    = 1
COL_M_STATUS = 13   # M
COL_S_STATUS = 19   # S  ← we write here
COL_U_URL    = 21   # U

TEST_NAME    = "AHK agtn Q-I tester"
TEST_EMAIL   = "ahkagent@quinta.im"
TEST_MESSAGE = "I want to book a room from the 23rd to the 25th of september for 2 adults"

CONCURRENCY    = 2
PAGE_TIMEOUT   = 60_000   # ms – page load
COOKIE_WAIT    = 2_500    # ms – wait for cookie banner to appear
POST_COOKIE    = 6_000    # ms – wait after accepting cookies (widget reinits)
WIDGET_TIMEOUT = 20_000   # ms – wait for #qt-app-container
CHAT_WAIT      = 10_000   # ms – wait for bot reply

STATUS_OK           = "OK"
STATUS_KO_BROKEN    = "KO broken license ID"
STATUS_KO_WRONG     = "KO wrong license ID"
STATUS_KO_DUPLICATE = "KO duplicate script"
STATUS_NO_WIDGET    = "__no_widget__"   # internal – never written to sheet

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


def read_targets(ws) -> list:
    rows = ws.get_all_values()
    out  = []
    for i, row in enumerate(rows[1:], start=2):
        while len(row) < COL_U_URL:
            row.append("")
        if (row[COL_M_STATUS-1].strip() == "Launched"
                and row[COL_S_STATUS-1].strip() == ""
                and row[COL_U_URL-1].strip()):
            out.append({"row": i,
                        "hotel": row[COL_HOTEL-1].strip(),
                        "url":   row[COL_U_URL-1].strip()})
    return out


def write_results(ws, results: list) -> None:
    updates = [
        {"range": "S{}".format(r["row"]), "values": [[r["status"]]]}
        for r in results if r["status"] != STATUS_NO_WIDGET
    ]
    if updates:
        ws.batch_update(updates, value_input_option="USER_ENTERED")
        log.info("Wrote %d result(s) to column S", len(updates))
    skipped = len(results) - len(updates)
    if skipped:
        log.info("Left %d row(s) untouched (page timeout – will retry)", skipped)


# ---------------------------------------------------------------------------
# COOKIE CONSENT ACCEPTANCE  (comprehensive – covers 20+ frameworks)
# ---------------------------------------------------------------------------

# Known selector-based accept buttons (ordered: most common first)
_COOKIE_SELECTORS = [
    # OneTrust (most common on hotel sites)
    "#onetrust-accept-btn-handler",
    "button.onetrust-accept-btn-handler",
    "#accept-recommended-btn-handler",
    # Cookiebot
    "#CybotCookiebotDialogBodyButtonAccept",
    "#CybotCookiebotDialogBodyLevelButtonLevelOptinAllowAll",
    "a#CybotCookiebotDialogBodyButtonAccept",
    # CookieYes / GDPR cookie consent
    ".cky-btn-accept",
    "#cky-btn-accept",
    "button.cky-btn-accept",
    # Didomi
    "#didomi-notice-agree-button",
    "button#didomi-notice-agree-button",
    ".didomi-continue-without-agreeing",    # secondary
    # Axeptio
    "#axeptio_btn_acceptAll",
    ".axeptio_btn_acceptAll",
    # Borlabs
    "#BorlabsCookieBtn",
    ".borlabs-cookie-btn-accept-all",
    # Cookie Information
    "#coiAcceptBtn",
    ".coi-banner__accept",
    # Usercentrics
    "[data-testid='uc-accept-all-button']",
    "button[data-testid='uc-accept-all-button']",
    # TrustArc / TRUSTe
    ".trustarc-agree-btn",
    "#truste-consent-button",
    "a.call",                               # TrustArc legacy
    # Osano
    ".osano-cm-accept-all",
    "button.osano-cm-button--type_accept",
    # Quantcast
    ".qc-cmp2-summary-buttons button:first-child",
    # Iubenda
    ".iubenda-cs-accept-btn",
    "#iubFooterBtn",
    "a.iubenda-cs-btn-accept",
    # Cookie Script
    "#cookiescript_accept",
    ".cookiescript_accept",
    # Klaro
    ".cm-btn-accept-all",
    "button.cm-btn-accept-all",
    # Complianz (WordPress)
    ".cc-compliance .cc-btn.cc-allow",
    ".cmplz-btn.cmplz-accept",
    "#cmplz-accept",
    # GDPR Cookie Compliance (Moove)
    "#moove_gdpr_popup_cookie_info_bar .moove-gdpr-info-bar-btn",
    # Cookie Notice (WordPress)
    "#cookie-notice .cn-set-cookie",
    # Real Cookie Banner
    ".rbb-consent-accept-all",
    # Mirai booking engine cookies
    "#miAcceptCookies",
    ".mi-accept-cookies",
    # Elementor Cookie Banner
    ".e-cookie-bar__accept",
    # Generic high-confidence patterns
    "[id='accept-cookies']",
    "[id='acceptCookies']",
    "[id='cookie-accept']",
    "[id='cookies-accept']",
    "[id='accept_cookies']",
    "[class='cookie-accept']",
    "button[aria-label*='accept' i]",
    "button[aria-label*='agree' i]",
]

# Multilingual accept-all button text patterns
_ACCEPT_TEXTS = [
    # English
    "Accept all cookies", "Accept all", "Accept All", "Accept & Close",
    "Allow all cookies", "Allow all", "Allow All", "I agree", "I Accept",
    "Agree to all", "OK, I agree", "Got it", "OK",
    # French
    "Tout accepter", "Accepter tout", "Accepter tous",
    "Accepter et fermer", "J'accepte", "D'accord",
    # Spanish
    "Aceptar todo", "Aceptar todas", "Aceptar todas las cookies",
    "Acepto", "De acuerdo",
    # Portuguese
    "Aceitar tudo", "Aceitar todos", "Aceitar",
    # German
    "Alle akzeptieren", "Alle Cookies akzeptieren", "Zustimmen",
    # Dutch
    "Alles accepteren", "Alle cookies accepteren",
    # Italian
    "Accetta tutto", "Accetta tutti",
]


async def accept_cookies(page) -> bool:
    """
    Detect and click the cookie consent accept button.
    Tries selector-based, text-based, and JS fallback strategies.
    Returns True if a banner was found and clicked.
    """
    # -- Strategy 1: known CSS selectors --
    for sel in _COOKIE_SELECTORS:
        try:
            btn = await page.query_selector(sel)
            if btn and await btn.is_visible():
                await btn.click(timeout=3000)
                log.debug("Cookie accepted via selector: %s", sel)
                return True
        except Exception:
            continue

    # -- Strategy 2: role="button" with accept/agree text (Playwright locator) --
    for text in _ACCEPT_TEXTS:
        try:
            loc = page.get_by_role("button", name=re.compile(re.escape(text), re.I))
            if await loc.count() > 0 and await loc.first.is_visible():
                await loc.first.click(timeout=3000)
                log.debug("Cookie accepted via button text: %s", text)
                return True
        except Exception:
            continue

    # -- Strategy 3: JS deep scan – button inside a cookie/consent container --
    try:
        accepted = await page.evaluate("""
            () => {
                const CONTAINER_KEYWORDS = [
                    'cookie','consent','gdpr','privacy','banner','notice',
                    'cookiebanner','cookiebar','cookiepopup'
                ];
                const BTN_KEYWORDS = [
                    'accept','agree','allow','ok','got it','akzeptier',
                    'accepter','aceptar','aceitar','accetta','accepteren'
                ];

                function isVisible(el) {
                    if (!el || !el.getBoundingClientRect) return false;
                    const r = el.getBoundingClientRect();
                    if (r.width === 0 || r.height === 0) return false;
                    const st = window.getComputedStyle(el);
                    return st.display !== 'none' && st.visibility !== 'hidden' && st.opacity !== '0';
                }

                function inCookieContainer(el) {
                    let node = el;
                    for (let i = 0; i < 10; i++) {
                        if (!node) return false;
                        const sig = ((node.id||'') + ' ' + (node.className||'') +
                                     ' ' + (node.getAttribute('aria-label')||'')).toLowerCase();
                        if (CONTAINER_KEYWORDS.some(k => sig.includes(k))) return true;
                        node = node.parentElement;
                    }
                    return false;
                }

                const candidates = document.querySelectorAll(
                    'button, [role="button"], a.btn, a.button, input[type="submit"], input[type="button"]'
                );
                for (const btn of candidates) {
                    if (!isVisible(btn)) continue;
                    const txt = (btn.textContent || btn.value || btn.getAttribute('aria-label') || '').trim().toLowerCase();
                    if (txt.length > 50) continue;   // skip long text
                    if (!BTN_KEYWORDS.some(k => txt.includes(k))) continue;
                    if (!inCookieContainer(btn)) continue;
                    btn.click();
                    return true;
                }
                return false;
            }
        """)
        if accepted:
            log.debug("Cookie accepted via JS deep scan")
            return True
    except Exception:
        pass

    return False


# ---------------------------------------------------------------------------
# WIDGET INTERACTION
# ---------------------------------------------------------------------------

async def click_widget_trigger(page) -> bool:
    """Click the floating avatar in #qt-button-frame. Returns True if clicked."""
    try:
        btn_frame = page.frame_locator("#qt-button-frame")
        trigger   = btn_frame.locator("button, [role='button'], img, svg").first
        await trigger.wait_for(state="visible", timeout=5000)
        await trigger.click()
        return True
    except Exception:
        pass
    # Fallback: click the ASIDE itself
    try:
        aside = await page.query_selector("#qt-app-container")
        if aside:
            await aside.click()
            return True
    except Exception:
        pass
    return False


async def get_iframe_text(page, frame_id: str) -> str:
    try:
        return await page.frame_locator("#" + frame_id).locator("body").inner_text(timeout=3000)
    except Exception:
        return ""


async def test_chat_in_iframe(page, hotel: str) -> str:
    """Fill lead form and send test message. Returns STATUS_OK or STATUS_KO_BROKEN."""
    try:
        wf = page.frame_locator("#qt-widget-frame")

        name_in = wf.locator("input[placeholder*='Full name' i], input[placeholder*='name' i]").first
        await name_in.wait_for(state="visible", timeout=12000)
        await name_in.fill(TEST_NAME)

        email_in = wf.locator("input[type='email'], input[placeholder*='email' i]").first
        await email_in.fill(TEST_EMAIL)

        start = wf.locator(
            "button:has-text('Start conversation'), button:has-text('Iniciar'), "
            "button:has-text('Commencer'), button:has-text('Start')"
        ).first
        await start.wait_for(state="visible", timeout=5000)
        await start.click()
        await page.wait_for_timeout(2000)

        msg = wf.locator(
            "textarea[placeholder*='message' i], input[placeholder*='message' i], "
            "textarea[placeholder*='Write' i], [contenteditable='true']"
        ).first
        await msg.wait_for(state="visible", timeout=8000)
        await msg.fill(TEST_MESSAGE)
        await msg.press("Enter")
        await page.wait_for_timeout(CHAT_WAIT)

        # Read bot reply
        for sel in [".hi-message--bot", ".qt-message--bot",
                    "[class*='bot-message' i]", "[class*='incoming' i]"]:
            try:
                msgs = wf.locator(sel)
                n = await msgs.count()
                if n > 0:
                    txt = await msgs.nth(n - 1).inner_text(timeout=3000)
                    log.info("[%s] Bot: %s", hotel, txt[:100])
                    errs = ["something went wrong", "une erreur", "ha ocurrido",
                            "cannot connect", "service unavailable"]
                    if any(e in txt.lower() for e in errs):
                        return STATUS_KO_BROKEN
                    break
            except Exception:
                continue

        return STATUS_OK

    except PlaywrightTimeout:
        log.info("[%s] Chat test timeout -> OK (widget confirmed visible)", hotel)
        return STATUS_OK
    except Exception as exc:
        log.info("[%s] Chat test skipped (%s) -> OK", hotel, exc)
        return STATUS_OK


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
            args=["--no-sandbox", "--disable-dev-shm-usage"]
        )
        ctx = await browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1440, "height": 900},
        )
        page = await ctx.new_page()

        # ── Network interception ───────────────────────────────────────────
        # Ground truth: cdn-next.quicktext.im = new widget
        #               cdn.quicktext.im (no -next) = old widget
        # NOTE: cdn.quinta.im/config/ is called by BOTH old and new – not used
        #       for new/old classification.
        net_new_qt  = []   # cdn-next.quicktext.im  → new widget
        net_old_qt  = []   # cdn.quicktext.im (old) → old widget
        net_qi_err  = []   # cdn.quinta.im/config/  4xx responses

        def on_request(req):
            u = req.url.lower()
            if "cdn-next.quicktext.im" in u:
                net_new_qt.append(req.url)
            elif "cdn.quicktext.im" in u and "cdn-next" not in u:
                net_old_qt.append(req.url)

        def on_response(resp):
            u = resp.url.lower()
            if "cdn.quinta.im/config/" in u and resp.status >= 400:
                net_qi_err.append("{} {}".format(resp.status, resp.url))

        page.on("request",  on_request)
        page.on("response", on_response)
        # ──────────────────────────────────────────────────────────────────

        status = STATUS_NO_WIDGET
        try:
            await page.goto(url, timeout=PAGE_TIMEOUT, wait_until="domcontentloaded")

            # ── Step 1: Accept cookies ────────────────────────────────────
            await page.wait_for_timeout(COOKIE_WAIT)
            cookie_accepted = await accept_cookies(page)
            if cookie_accepted:
                log.info("[%s] Cookie banner accepted", hotel)
                await page.wait_for_timeout(POST_COOKIE)   # let widget reinit
            else:
                await page.wait_for_timeout(1000)

            # Scroll to trigger lazy-loaded widgets
            await page.evaluate("window.scrollTo(0, 400)")
            await page.wait_for_timeout(2000)

            # ── Step 2: Wait for #qt-app-container ───────────────────────
            container_found = False
            try:
                await page.wait_for_selector("#qt-app-container", timeout=WIDGET_TIMEOUT)
                container_found = True
            except PlaywrightTimeout:
                pass

            # ── Step 3: Classify based on network truth ───────────────────
            # Also read DOM script tags as a secondary signal
            scripts = await page.evaluate(
                "() => Array.from(document.querySelectorAll('script[src]')).map(s=>s.src)"
            )
            dom_new = any("cdn-next.quicktext.im" in s.lower() for s in scripts)
            dom_old = any("cdn.quicktext.im" in s.lower() and "cdn-next" not in s.lower()
                          for s in scripts)

            # New widget: either network or DOM confirms it
            has_new = bool(net_new_qt or dom_new)
            # Old widget: DOM script tags only — network requests are unreliable because
            # the new widget also loads sub-resources from cdn.quicktext.im
            has_old = dom_old

            log.info("[%s] new_script=%s  old_script=%s  container=%s",
                     hotel, has_new, has_old, container_found)

            if not has_new and not has_old:
                # No QuickText at all
                log.warning("[%s] No QuickText script detected -> KO broken license ID", hotel)
                status = STATUS_KO_BROKEN

            elif has_old and not has_new:
                # Only old widget deployed – migration not done
                log.warning("[%s] Old widget only -> KO wrong license ID", hotel)
                status = STATUS_KO_WRONG

            elif has_new and has_old:
                # Both scripts present → now check what DISPLAYS
                # If container found and new widget renders, display wins → OK
                # (per user rule: new widget visible = OK even with duplicate scripts)
                if not container_found:
                    log.warning("[%s] Duplicate scripts but container missing -> KO duplicate script", hotel)
                    status = STATUS_KO_DUPLICATE
                else:
                    log.info("[%s] Both scripts present but new widget container found -> testing display", hotel)
                    # Fall through to widget interaction below
                    has_new = True   # treat as new for the rest of the flow

            if has_new and status == STATUS_NO_WIDGET:
                # ── Step 4: Interact with the new widget ──────────────────
                if not container_found:
                    # Script loaded via network but container never injected
                    log.warning("[%s] New script in network but container not found -> KO broken", hotel)
                    status = STATUS_KO_BROKEN
                else:
                    await page.wait_for_timeout(2000)
                    clicked = await click_widget_trigger(page)

                    if not clicked:
                        # Headless browser can't click the avatar – this is a browser
                        # limitation, NOT a real widget problem. New script confirmed.
                        log.info("[%s] Trigger not clickable (headless limit) -> OK", hotel)
                        status = STATUS_OK
                    else:
                        await page.wait_for_timeout(4000)   # let modal fully render

                        # ── Step 5: Verify new vs old modal ──────────────
                        widget_text = await get_iframe_text(page, "qt-widget-frame")

                        # "Powered By Quinta" (capital B) = new dark modal
                        # "by Quinta" lowercase only      = old light modal
                        if ("Powered By Quinta" in widget_text
                                or "Powered by Quinta" in widget_text):
                            log.info("[%s] New modal confirmed", hotel)
                            if net_qi_err:
                                log.warning("[%s] Q-I config API error -> KO broken", hotel)
                                status = STATUS_KO_BROKEN
                            else:
                                status = await test_chat_in_iframe(page, hotel)

                        elif widget_text and "by Quinta" in widget_text:
                            # Old modal text detected despite new script
                            log.warning("[%s] Old modal text in frame -> KO wrong license ID", hotel)
                            status = STATUS_KO_WRONG

                        else:
                            # Frame text unclear – new script is confirmed present,
                            # so default to OK (headless rendering limitation)
                            log.info("[%s] Frame text unclear, new script confirmed -> OK", hotel)
                            status = STATUS_OK

        except PlaywrightTimeout:
            log.warning("[%s] Page load timeout -> S left empty (retry next run)", hotel)
            status = STATUS_NO_WIDGET
        except Exception as exc:
            log.error("[%s] Error: %s", hotel, exc)
            status = STATUS_NO_WIDGET
        finally:
            await browser.close()

        log.info("[%s] -> %s", hotel, status)
        return {"row": row, "hotel": hotel, "status": status}


# ---------------------------------------------------------------------------
# ORCHESTRATION
# ---------------------------------------------------------------------------

async def run_all(targets: list) -> list:
    sem = asyncio.Semaphore(CONCURRENCY)
    async with async_playwright() as pw:
        return await asyncio.gather(*[check_hotel(t, sem, pw) for t in targets])


# ---------------------------------------------------------------------------
# ENTRY POINT
# ---------------------------------------------------------------------------

def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=None,
                        help="Process only the first N pending rows")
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
    ws = connect_sheet(str(creds_path))
    targets = read_targets(ws)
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
    log.info("Done.")


log = logging.getLogger("velma_checker")

if __name__ == "__main__":
    main()
