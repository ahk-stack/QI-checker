# Velma Q-I Migration Checker

Automatically checks each "Launched" hotel URL for the new Velma/Q-I widget,
tests the chat, and writes OK / KO-xxx back to column S of the migration sheet.

---

## One-time setup (≈ 10 minutes)

### 1 — Install Python dependencies

```powershell
cd C:\Users\AkramHKIRI\Downloads\Support-Kanban-board\velma-checker
pip install -r requirements.txt
playwright install chromium
```

---

### 2 — Create a Google Service Account

This gives the script read/write access to the sheet without your personal login.

1. Go to https://console.cloud.google.com/
2. Create a new project (e.g. "Velma Checker")
3. Enable **Google Sheets API** and **Google Drive API**
   - APIs & Services → Enable APIs → search and enable both
4. Create a service account
   - APIs & Services → Credentials → Create Credentials → Service Account
   - Name: `velma-checker`  → Create and continue → Done
5. Download the JSON key
   - Click the service account → Keys tab → Add Key → Create new key → JSON
   - Save the downloaded file as `service_account.json` in this folder
6. Copy the service account email from the JSON file (looks like `velma-checker@yourproject.iam.gserviceaccount.com`)

---

### 3 — Share the Google Sheet with the service account

1. Open the migration sheet:
   https://docs.google.com/spreadsheets/d/10_FbX7TKrX7ZhG03kY5uxsvHnpYZERjSdryYZg-aOPU/edit
2. Click **Share** (top right)
3. Paste the service account email → set role to **Editor** → Send

---

### 4 — Test the script manually

```powershell
python velma_checker.py
```

You should see log output for each hotel URL, ending with a summary.
A `run_YYYYMMDD_HHMM.log` file is written next to the script.

---

## Schedule daily via Windows Task Scheduler

1. Open **Task Scheduler** (search in Start menu)
2. Action → **Create Basic Task**
3. Name: `Velma Q-I Checker`
4. Trigger: **Daily** → set time (e.g. 07:00)
5. Action: **Start a program**
   - Program: `C:\Users\AkramHKIRI\Downloads\Support-Kanban-board\velma-checker\run_daily.bat`
6. Finish → right-click the task → **Run** to test immediately

---

## What the script does (daily run logic)

```
Read all rows from sheet tab "Q-I Migration"
  → filter: M = "Launched"  AND  S = ""  AND  U has a URL
  → for each matching row (new rows are picked up automatically):
      1. Visit the URL in a headless Chromium browser
      2. Detect new Velma widget:
           - Script tag pointing to velma/quinta CDN
           - "Powered By Quinta" text in DOM
           - Bottom-right avatar element
      3. If NO widget → leave S empty, move on
      4. If widget found:
           a. Check for duplicate <script> tags → KO duplicate script
           b. Check for API 4xx/5xx on widget load → KO broken license ID
           c. Otherwise: open chat, fill form (AHK agtn Q-I tester / ahkagent@quinta.im)
              Send: "I want to book a room from the 23rd to the 25th..."
              Read bot response → if error message → KO broken license ID
              Otherwise → OK
      5. Write result to column S
```

---

## Column S dropdown values (must match sheet validation exactly)

| Value | Meaning |
|---|---|
| `OK` | New widget detected, chat working |
| `KO broken license ID` | Widget loads but API fails / chat returns error |
| `KO wrong license ID` | Widget loads but responds for wrong hotel |
| `KO duplicate script` | Two Velma script tags found on same page |

Rows with no widget detected: column S is left empty (retry on next run).

---

## Files

| File | Purpose |
|---|---|
| `velma_checker.py` | Main script |
| `requirements.txt` | Python dependencies |
| `run_daily.bat` | Wrapper for Windows Task Scheduler |
| `service_account.json` | Your Google credentials (not committed to git) |
| `run_YYYYMMDD_HHMM.log` | Per-run log files (auto-generated) |
