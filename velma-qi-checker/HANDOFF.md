# Velma Q-I Checker — Project Handoff

_Last updated: 04 Jun 2026 — validation batch confirmed 3 corrections (Alameda Benidorm, Alameda Apartments, Gold Arcos)_

## Status
Fully operational. Runs daily at 10:00 Tunisia time via Windows Task Scheduler.
Dashboard available at http://localhost:5000 (auto-starts on login via Startup folder).

---

## Project directory
`C:\Users\AkramHKIRI\Documents\Claude\Projects\velma-qi-checker`

## Files
| File | Purpose |
|---|---|
| `velma_checker.py` | Main checker — entry point |
| `recheck_rows.py` | Force-recheck specific rows by number (bypasses S="" filter) |
| `teams_alert.py` | Posts daily summary to Teams (Power Automate webhook) |
| `app.py` | Flask dashboard (http://localhost:5000) |
| `templates/index.html` | Dashboard UI |
| `dataverse_client.py` | Fetches Q-I status from Q-BI (Dataverse Connectivity view) |
| `.dv_token_cache.bin` | Cached M365 token — auto-refreshed, delete to force re-login |
| `.dv_columns.json` | Discovered Dataverse column names — delete to re-discover |
| `service_account.json` | Google service account credentials |
| `run_daily.bat` | Task Scheduler wrapper |
| `open_dashboard.bat` | Double-click to open dashboard in browser |
| `run_app_silent.vbs` | Silent launcher (placed in Windows Startup folder) |
| `history.csv` | Cumulative log — every hotel ever checked, with datetime |
| `run_YYYYMMDD_HHMM.log` | Per-run detailed logs |
| `task_fixed.xml` | Task Scheduler XML backup |

---

## Google Sheet
- Sheet ID: `1pIM7gmceRA1s-kJcBSuGuo99Jx-78EpF5diFgPyHYKo` (original sheet — switched 11 Jun 2026)
- Tab: `Q-I Migration` (GID 1032348773)
- Column M = must be "Launched" to be checked
- Column S = result written by script
- Column U = hotel website URL

---

## Detection logic (FINAL — as of 04 Jun 2026)
Three independent signal sources — all combined for maximum reliability:

### Signal sources
| Source | How | What it catches |
|---|---|---|
| **Network** (`net_new_qt`) | `page.on("request")` intercepts | Direct cdn-next CDN requests |
| **Network** (`net_snippets`) | `page.on("request")` intercepts `snippets.quicktext.im` | Q-I chat API active (most reliable) |
| **DOM scan** (`dom_new/old`) | `querySelectorAll('script[src]')` at end | Static HTML script tags |
| **MutationObserver** (`mo_new/old`) | Injected `add_init_script` watches DOM live | GTM/lazy-loaded dynamic scripts |
| **Console** (`console_new`) | `page.on("console")` listens for "Quinta" | New Q-I widget served from old CDN URL |

```
has_new = net_new_qt OR net_snippets OR dom_new OR mo_new OR console_new
has_old = dom_old OR mo_old OR (net_old_qt AND NOT has_new)
```

### Anti-detection
- `channel="chrome"` (real Chrome, not Chromium) — **required** for `snippets.quicktext.im` to load
- `--disable-blink-features=AutomationControlled`, `navigator.webdriver=undefined`, `playwright-stealth`
- Mouse movement + scroll simulation after cookie acceptance

### Known limitation — some Warwick group pages
Warwick Grand-Place Brussels (`/warwick-brussels`) and Warwick Hotels group homepage (`/`) have Q-I widget confirmed by manual check but it never loads in headless even with full stealth. The `widget.min.js` detection is too aggressive on these specific pages. **These must be manually overridden to OK** when confirmed by the AM. All other Warwick hotel pages work correctly.

### Classification
| Result | Condition |
|---|---|
| OK | `has_new` only (no old script) + qi_ok |
| KO broken license ID | `has_new` only + qi_err, OR nothing detected at all |
| KO wrong license ID | `has_old` only — old widget confirmed in DOM or MutationObserver |
| KO duplicate script | `has_new` AND `has_old` both present — always, regardless of qi |
| **check manually** | `cdn.quicktext.im` hit on network BUT no script tag found in DOM or MO — ambiguous (could be new Q-I widget on a bot-resistant page, see below) |
| S left empty | Page load timeout — retried next run |

### The "check manually" case explained
When the only signal is a network call to `cdn.quicktext.im` with NO matching `<script>` tag in the DOM (static or injected), the automated result is unreliable. This means:
- The old widget was NOT injected via GTM (GTM injection always appears in MutationObserver)
- Yet `cdn.quicktext.im` was loaded somehow — likely from a `<script>` in an iframe or shadow DOM we can't inspect
- In practice, this has occurred on pages where the Q-I widget's own bot-detection blocks the headless browser from loading the full widget stack

**Action when you see "check manually":** open the URL in a real browser, look for the Quicktext chat button. If it appears with Quinta branding → override to OK. If it appears with old Velma branding → override to KO wrong license ID.

### Smart wait
- Polls every 500ms for `net_new_qt` OR `net_snippets` OR `console_new` OR `window.__velma_new`
- Exits as soon as **any** new-widget signal fires
- Max **45s** + 3s CONFIG_EXTRA buffer (some hotels e.g. Prima Music Eilat load widget at ~29s)
- **NEVER exits on config response alone** — old widget calls same config API

### Key lessons learned
1. Old widget also calls `cdn.quinta.im/config/` → never use config as exit trigger
2. GTM-loaded widgets inject `<script>` dynamically → MutationObserver catches them
3. Some sites override `window.scrollTo` → wrapped in try/catch
4. Invalid URLs (plain text in sheet) → normalised (add https://) or skipped gracefully
5. **Visual appearance ≠ ground truth** — some hotels keep the old avatar/button style but run the new Q-I backend (`cdn-next.quicktext.im`). Detection must rely on script URL only. Old-looking avatar + `cdn-next` in scripts = **OK**.

---

## Performance
- `CONCURRENCY = 4` parallel browsers
- Typical: 5-8s per hotel (exits as soon as new widget confirmed)
- 15 hotels ≈ ~2-3 minutes

---

## Key commands
```
python velma_checker.py               # all pending rows (M=Launched, S=empty)
python velma_checker.py --limit 15   # test batch of 15
python recheck_rows.py 53 55 61      # force-recheck specific rows
python app.py                         # start dashboard manually
```

---

## Dashboard (http://localhost:5000)
- Stats cards, history table (datetime + hotel + website + status badge)
- Filters: hotel name, status, date
- Log file viewer (click any log to read inline)
- "Run now" button with live streaming output
- Auto-refresh every 60s
- **Persistence:** `run_app_silent.vbs` in Windows Startup folder
- Flask reads HTML directly from disk: `Response(file.read_text(), "text/html")` — no Jinja2 cache

---

## history.csv format
```
datetime,hotel,url,status
2026-06-04 09:00,Hotel Name,https://...,OK
```
- Header: `datetime,hotel,url,status`
- Read with `encoding='utf-8-sig'` (BOM-safe)
- Written by both `velma_checker.py` (main) and `recheck_rows.py`
- Via shared `append_history()` function

---

## Teams alert
- Channel: Team AM → General
- Webhook: Power Automate Workflow (URL stored in `teams_alert.py`)
- Posts Adaptive Card with hotel names, real URLs, color-coded statuses, **and Q-BI dashboard status**
- HTTP 202 = accepted (Power Automate processes asynchronously)
- Called automatically at end of every run

### Q-BI column in the card
The alert now includes a "Q-BI" column showing the Q-I status from the Dataverse Connectivity view:
- ✅ OK — Q-I enabled in Q-BI
- ❌ Not Ok — Q-I not enabled in Q-BI
- ➖ — hotel not found in Dataverse (name/URL mismatch)

This lets you cross-check the automated detection result against the dashboard in one glance.
If Dataverse is unreachable (network/auth), the alert is still sent — just without the Q-BI column.

---

## Task Scheduler
- Task name: "Velma Q-I Checker"
- Schedule: daily at 10:00 (Tunisia = UTC+1, machine local time)
- **StartWhenAvailable = true** → runs on login if PC was off at 9am
- **DisallowStartIfOnBatteries = false** → runs on battery too
- **RestartOnFailure** → retries up to 2× (5min gap) if script crashes
- **RunOnlyIfNetworkAvailable** → skips if no internet

---

## Google auth
Service account: `q-i-migration-checker@q-i-checker.iam.gserviceaccount.com`
Key ID: `bfd1036daa72...` (created 02 Jun 2026)
If "Invalid JWT Signature": Win+I → Time & Language → Sync now (clock drift)
`_patch_google_clock()` in velma_checker.py auto-corrects small skews via google.com Date header.

---

## Known issues / notes
- **HCC** (row ~105): URL in sheet is text "HCC Hotels" not a real URL — fix in sheet
- **Vista Express** (row ~135): same issue, URL is "Vista Express" text — fix in sheet
- **MYND Adeje**: consistently shows no widget across all detection methods — check manually
- **asyncio.Event hang**: NEVER use `asyncio.Event` with Playwright callbacks — use polling loop
- **Flask template cache**: serve HTML with `Response(file.read_text(), "text/html")` not `render_template()`
- **Multiple Flask processes**: kill all Python on port 5000, restart if dashboard behaves strangely
- **window.scrollTo override**: wrapped in try/catch — some hotels override this function
