# Velma Q-I Checker — Session Handoff

## What was built
Python agent (`velma_checker.py`) that:
1. Reads Google Sheet (copy): `10_FbX7TKrX7ZhG03kY5uxsvHnpYZERjSdryYZg-aOPU` tab `Q-I Migration` (GID 1032348773)
2. Filters rows: M="Launched" AND S="" AND U has URL
3. Accepts cookie banners (20+ frameworks covered)
4. Detects new Velma widget via **cdn-next.quicktext.im** (ground truth)
5. Writes OK / KO broken license ID / KO wrong license ID / KO duplicate script to column S
6. Scheduled daily at 07:00 via Windows Task Scheduler ("Velma Q-I Checker")

## Key detection logic
- **New widget** = `cdn-next.quicktext.im` in DOM script tags OR network requests
- **Old widget** = `cdn.quicktext.im` WITHOUT `-next`
- `cdn.quinta.im/config/` is called by BOTH old and new — NOT used for classification
- Widget renders inside iframes: `#qt-button-frame` (trigger), `#qt-widget-frame` (chat)
- `#qt-app-container` (ASIDE) is injected into body ~8-10s after page load

## Remaining bugs to fix (next session priority)

### Bug 1 — Container missing after cookie acceptance
Hotels: Royal Passeig De Gracia (row 77), MYND Yaiza (row 155)
- Both have `cdn-next.quicktext.im` in network requests (new widget confirmed)
- Cookie banner IS accepted successfully
- BUT `#qt-app-container` never appears within 15s timeout
- User confirmed: new widget IS visible on these sites
- Fix needed: after cookie acceptance, try `page.reload()` OR increase POST_COOKIE wait to 6s OR wait for network idle before starting widget timeout

### Bug 2 — Zero QuickText traffic on some Launched hotels
Hotels: Buendia Corralejo Fuerteventura (row 164), Pintor El Greco Toledo (row 174)
- No `quicktext.im` scripts or network requests detected at all
- Cookie banners ARE being accepted
- User confirmed: new widget IS visible on these sites
- Possible causes:
  a) Widget loads only after page scroll (try `page.evaluate("window.scrollTo(0, 300)")`)
  b) Widget loaded inside a sub-iframe from a booking engine
  c) Widget uses a different CDN not yet detected
  d) Geo-blocked from headless browser IP — try adding `locale: "fr-FR"` or `geolocation`
- Fix needed: after cookie acceptance, scroll page + wait 8s + check again

### Bug 3 — Alameda already corrected in current code
- Row 145: correctly detects `KO wrong license ID` (old widget only)
- Need to WRITE this correction to the sheet (currently not done)

## Rows already written to sheet (do NOT re-process)
Rows 2, 3, 4, 5, 6 → OK (test_write_5)
Rows 7, 33, 58, 83, 108 → OK (assessment batch 1)
Rows 8, 17, 27, 38, 47, 57, 67, 87, 97, 106, 117, 126, 136, 145, 155, 164, 174, 183, 193 → various (assessment batch 2 & 3)
NOTE: rows 77, 145, 155, 164, 174 have WRONG values written — need correction

## Files location
`C:\Users\AkramHKIRI\Downloads\Support-Kanban-board\velma-checker\`
- `velma_checker.py` — main script (latest version with cookie logic)
- `service_account.json` — Google credentials (already placed)
- `run_daily.bat` — Task Scheduler wrapper
- `requirements.txt`

## Test credentials for chat
- Name: AHK agtn Q-I tester
- Email: ahkagent@quinta.im
- Message: "I want to book a room from the 23rd to the 25th of september for 2 adults"

## To continue in new session
1. Open `velma_checker.py`
2. Fix Bug 1: in `check_hotel`, after `cookie_accepted`, add:
   `if cookie_accepted: await page.reload(wait_until="domcontentloaded"); await page.wait_for_timeout(3000)`
3. Fix Bug 2: after cookie acceptance + reload, add scroll:
   `await page.evaluate("window.scrollTo(0, 400)")`  then wait 5s before widget timeout
4. Write Alameda correction: set row 145 S = "KO wrong license ID"
5. Re-run test_corrections.py to validate
6. Launch full run on all remaining pending rows
