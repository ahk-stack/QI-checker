"""
Teams alert sender for Velma Q-I Checker.
Posts a daily summary card to the configured Teams channel via a Power Automate Workflow webhook.
"""

import json
import urllib.request
import urllib.error
from datetime import datetime

# ── Paste your Power Automate Workflow webhook URL here ──────────────────────
TEAMS_WEBHOOK_URL = "https://default4935953b2a5348c5a7058375353406.fe.environment.api.powerplatform.com:443/powerautomate/automations/direct/workflows/3e34f6d36b7b42c0961c30850e6218b5/triggers/manual/paths/invoke?api-version=1&sp=%2Ftriggers%2Fmanual%2Frun&sv=1.0&sig=GQtv-Bzi-HUXH9a10XARhOFEnXjP46GU1CiGb_-22_Y"
# ─────────────────────────────────────────────────────────────────────────────

STATUS_EMOJI = {
    "OK":                   "✅",
    "KO broken license ID": "🔴",
    "KO wrong license ID":  "🟠",
    "KO duplicate script":  "🟡",
    "check manually":       "🔍",
}

QI_DASH_EMOJI = {
    "ok":      "✅",
    "not ok":  "❌",
}


def send_teams_alert(results: list, run_date: str = None,
                     qi_dashboard: dict = None,
                     hide_ok: bool = True) -> bool:
    """
    Post a summary card to Teams.
    results:      list of {"hotel": str, "url": str, "status": str}
    qi_dashboard: optional dict {hotel_name -> qi_status_str} from Dataverse.
                  When provided, a Q-BI column is added to the card table.
    hide_ok:      when True (default) only non-OK rows appear in the detail
                  table; OK hotels are counted in the summary line only.
                  Keeps payloads small for large batches (Teams ~28 KB limit).
    Returns True on success.
    """
    if not TEAMS_WEBHOOK_URL or TEAMS_WEBHOOK_URL.startswith("PASTE"):
        print("[teams] Webhook URL not configured — alert skipped.")
        return False

    if run_date is None:
        run_date = datetime.now().strftime("%d %b %Y")

    # Count statuses
    from collections import Counter
    counts = Counter(r["status"] for r in results if r["status"] != "__no_widget__")
    processed = [r for r in results if r["status"] != "__no_widget__"]
    skipped   = [r for r in results if r["status"] == "__no_widget__"]

    show_qbi = bool(qi_dashboard)

    summary_lines = "  ".join(
        f"{STATUS_EMOJI.get(s, '❓')} **{s}**: {n}" for s, n in sorted(counts.items())
    )
    if skipped:
        summary_lines += f"  ⏭️ **Skipped**: {len(skipped)}"

    # ── Column widths (weight-based) ─────────────────────────────────────────
    W_EMOJI      = "auto"
    W_HOTEL      = "stretch"
    W_DETECTION  = 3
    W_QBI        = 2

    def _tb(text, bold=False, wrap=False, subtle=False):
        b = {"type": "TextBlock", "text": text, "wrap": wrap}
        if bold:
            b["weight"] = "Bolder"
        if subtle:
            b["isSubtle"] = True
        return b

    def _col(width, *items):
        return {"type": "Column", "width": width,
                "items": list(items), "verticalContentAlignment": "Center"}

    # Header row
    header_cols = [
        _col(W_EMOJI,     _tb(" ")),
        _col(W_HOTEL,     _tb("Hotel",     bold=True)),
        _col(W_DETECTION, _tb("Detection", bold=True)),
    ]
    if show_qbi:
        header_cols.append(_col(W_QBI, _tb("Q-BI", bold=True)))

    header_row = {
        "type": "ColumnSet",
        "separator": True,
        "style": "emphasis",
        "bleed": True,
        "columns": header_cols,
    }

    # Data rows — omit OK rows when hide_ok=True to keep payload under ~28 KB
    table_results = [r for r in results if not hide_ok or r["status"] != "OK"]
    ok_count = sum(1 for r in results if r["status"] == "OK")
    if hide_ok and ok_count:
        ok_note = {
            "type": "TextBlock",
            "text": f"✅ {ok_count} hotel(s) confirmed OK — not listed individually.",
            "wrap": True,
            "isSubtle": True,
            "spacing": "Small",
        }
    else:
        ok_note = None

    data_rows = []
    for r in table_results:
        emoji  = STATUS_EMOJI.get(r["status"], "⏭️" if r["status"] == "__no_widget__" else "❓")
        status = "Skipped" if r["status"] == "__no_widget__" else r["status"]
        url    = r.get("url", "")
        name   = r["hotel"] or "(unnamed)"
        link   = f"[{name}]({url})" if url else name

        row_cols = [
            _col(W_EMOJI,     _tb(emoji)),
            _col(W_HOTEL,     _tb(link, wrap=True)),
            _col(W_DETECTION, _tb(status, wrap=True)),
        ]
        if show_qbi:
            qi_raw  = (qi_dashboard or {}).get(r["hotel"])
            qi_disp = QI_DASH_EMOJI.get((qi_raw or "").lower().strip(), "➖")
            qi_text = qi_raw if qi_raw else "—"
            row_cols.append(_col(W_QBI, _tb(f"{qi_disp} {qi_text}", wrap=False)))

        data_rows.append({
            "type": "ColumnSet",
            "separator": True,
            "columns": row_cols,
        })

    # Adaptive Card payload
    card = {
        "type": "message",
        "attachments": [
            {
                "contentType": "application/vnd.microsoft.card.adaptive",
                "contentUrl": None,
                "content": {
                    "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
                    "type": "AdaptiveCard",
                    "version": "1.4",
                    "body": [
                        {
                            "type": "TextBlock",
                            "text": f"🤖 Velma Q-I Daily Check — {run_date}",
                            "weight": "Bolder",
                            "size": "Large",
                            "color": "Accent",
                        },
                        {
                            "type": "TextBlock",
                            "text": (
                                f"**{len(processed)}** hotel(s) processed  |  "
                                f"{summary_lines}"
                            ),
                            "wrap": True,
                            "spacing": "Small",
                        },
                        *([ok_note] if ok_note else []),
                        header_row,
                        *data_rows,
                    ],
                },
            }
        ],
    }

    payload = json.dumps(card).encode("utf-8")
    print(f"[teams] Payload size: {len(payload)/1024:.1f} KB  |  table rows: {len(table_results)}")
    req = urllib.request.Request(
        TEAMS_WEBHOOK_URL,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = resp.read().decode()
            print(f"[teams] Alert sent — HTTP {resp.status}  {body[:80]}")
            return True
    except urllib.error.HTTPError as e:
        print(f"[teams] HTTP error {e.code}: {e.read().decode()[:200]}")
    except Exception as exc:
        print(f"[teams] Alert failed: {exc}")
    return False
