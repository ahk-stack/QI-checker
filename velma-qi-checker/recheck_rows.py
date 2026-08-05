"""
Force-recheck specific rows regardless of current S value.
Usage:  python recheck_rows.py [row_numbers...]
        python recheck_rows.py          # defaults to the known bad rows
"""

import asyncio
import sys
import logging
from pathlib import Path
from datetime import datetime

from velma_checker import (
    connect_sheet, write_results, check_hotel, run_all,
    COL_HOTEL, COL_M_STATUS, COL_U_URL, STATUS_NO_WIDGET,
    _patch_google_clock, append_history,
)

DEFAULT_ROWS = [77, 145, 155, 164, 174]


def read_forced_targets(ws, row_numbers: list[int]) -> list:
    rows = ws.get_all_values()
    row_set = set(row_numbers)
    out = []
    for i, row in enumerate(rows[1:], start=2):
        if i not in row_set:
            continue
        while len(row) < COL_U_URL:
            row.append("")
        url = row[COL_U_URL - 1].strip()
        if not url:
            print(f"Row {i}: no URL in column U — skipping")
            continue
        out.append({
            "row":   i,
            "hotel": row[COL_HOTEL - 1].strip(),
            "url":   url,
        })
    return out


def main():
    script_dir = Path(__file__).parent
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s  %(levelname)-8s  %(message)s",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(
                str(script_dir / "recheck_{}.log".format(
                    datetime.now().strftime("%Y%m%d_%H%M"))),
                encoding="utf-8"),
        ],
    )

    creds_path = script_dir / "service_account.json"
    if not creds_path.exists():
        print("ERROR: service_account.json not found.")
        sys.exit(1)

    row_nums = [int(x) for x in sys.argv[1:]] if len(sys.argv) > 1 else DEFAULT_ROWS
    print(f"Force-rechecking rows: {row_nums}")

    _patch_google_clock()
    ws = connect_sheet(str(creds_path))
    targets = read_forced_targets(ws, row_nums)
    if not targets:
        print("No valid targets found.")
        return

    print(f"Targets: {[t['hotel'] for t in targets]}")
    results = asyncio.run(run_all(targets))

    for r in results:
        marker = "SKIP (timeout)" if r["status"] == STATUS_NO_WIDGET else r["status"]
        print(f"  Row {r['row']:>3}  {r['hotel']:<40}  -> {marker}")

    write_results(ws, results)
    append_history(script_dir, results)
    print("Done.")


if __name__ == "__main__":
    main()
