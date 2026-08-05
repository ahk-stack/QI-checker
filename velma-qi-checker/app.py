"""
Velma Q-I Checker — Local Dashboard
Run with: python app.py
Then open: http://localhost:5000
"""

import csv
import json
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path

from flask import Flask, jsonify, render_template, request, Response

BASE_DIR     = Path(__file__).parent
HISTORY_CSV  = BASE_DIR / "history.csv"
LOG_PATTERN  = "run_*.log"
SCHEDULER_LOG = BASE_DIR / "run_scheduler.log"

app = Flask(__name__)
app.config["TEMPLATES_AUTO_RELOAD"] = True
_run_lock = threading.Lock()
_run_status = {"running": False, "started_at": None, "output": []}


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------

@app.route("/api/history")
def api_history():
    rows = []
    if HISTORY_CSV.exists():
        with open(HISTORY_CSV, encoding="utf-8-sig") as f:   # utf-8-sig strips BOM
            for r in csv.DictReader(f):
                # normalise: always expose a "datetime" key
                if "datetime" not in r and "date" in r:
                    r["datetime"] = r["date"]
                rows.append(r)
    rows.reverse()   # newest first
    return jsonify(rows)


@app.route("/api/logs")
def api_logs():
    files = sorted(BASE_DIR.glob(LOG_PATTERN), reverse=True)
    return jsonify([f.name for f in files[:30]])


@app.route("/api/logs/<filename>")
def api_log_content(filename):
    path = BASE_DIR / filename
    if not path.exists() or not path.name.startswith("run_"):
        return jsonify({"error": "not found"}), 404
    return jsonify({"content": path.read_text(encoding="utf-8", errors="replace")})


@app.route("/api/run-status")
def api_run_status():
    return jsonify(_run_status)


@app.route("/api/run", methods=["POST"])
def api_run():
    if not _run_lock.acquire(blocking=False):
        return jsonify({"error": "A run is already in progress"}), 409

    limit = request.json.get("limit") if request.json else None
    _run_status.update(running=True, started_at=datetime.now().isoformat(), output=[])

    def _do_run():
        cmd = [sys.executable, str(BASE_DIR / "velma_checker.py")]
        if limit:
            cmd += ["--limit", str(limit)]
        try:
            proc = subprocess.Popen(
                cmd, cwd=str(BASE_DIR),
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace"
            )
            for line in proc.stdout:
                _run_status["output"].append(line.rstrip())
            proc.wait()
        finally:
            _run_status["running"] = False
            _run_lock.release()

    threading.Thread(target=_do_run, daemon=True).start()
    return jsonify({"started": True})


@app.route("/api/stats")
def api_stats():
    if not HISTORY_CSV.exists():
        return jsonify({"total": 0, "by_status": {}, "by_date": {}})

    by_status = {}
    by_date   = {}
    total     = 0
    with open(HISTORY_CSV, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            s = r.get("status", "")
            # support both old "date" and new "datetime" column
            d = (r.get("datetime") or r.get("date", ""))[:10]
            by_status[s] = by_status.get(s, 0) + 1
            by_date[d]   = by_date.get(d, 0) + 1
            total += 1

    return jsonify({"total": total, "by_status": by_status, "by_date": by_date})


# ---------------------------------------------------------------------------
# Frontend
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    html = (BASE_DIR / "templates" / "index.html").read_text(encoding="utf-8")
    return Response(html, mimetype="text/html")


if __name__ == "__main__":
    print("Velma Q-I Dashboard -> http://localhost:5000")
    app.run(debug=False, port=5000)
