"""
Dataverse client — Q-BI Connectivity view
------------------------------------------
Fetches Q-I widget status from the Q-BI dashboard (Dataverse entity qtxt_m21,
"Connectivity" view) and returns a lookup dict by URL (primary) and hotel name
(fallback) so velma_checker can enrich the Teams alert card.

Auth: MSAL device-code flow against the user's personal M365 account.
      Token is cached in .dv_token_cache.bin — re-authentication only needed
      when the cache expires (~90 days by default).

Column discovery: on first run the saved-query FetchXML is parsed to find
      logical column names for "Hotels", "Q-I", and "URL". Stored in
      .dv_columns.json — delete this file to force re-discovery.
"""

import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlparse

import msal
import requests

# ── Config ────────────────────────────────────────────────────────────────────
DATAVERSE_URL    = "https://orge86f3935.crm4.dynamics.com"
ENTITY_SET_NAME  = "qtxt_m21s"   # OData collection name (plural of qtxt_m21)
VIEW_ID          = "6c30e6bf-ba46-ec11-8c62-6045bd8dbcfe"

# Azure CLI client ID — no admin consent required for Dataverse in most tenants
CLIENT_ID = "04b07795-8ddb-461a-bbee-02f9e1bf7b46"
AUTHORITY = "https://login.microsoftonline.com/common"
SCOPES    = [f"{DATAVERSE_URL}/.default"]

_DIR         = Path(__file__).parent
TOKEN_CACHE  = _DIR / ".dv_token_cache.bin"
COLUMNS_FILE = _DIR / ".dv_columns.json"
# ─────────────────────────────────────────────────────────────────────────────


def _get_access_token() -> str:
    cache = msal.SerializableTokenCache()
    if TOKEN_CACHE.exists():
        cache.deserialize(TOKEN_CACHE.read_text(encoding="utf-8"))

    app = msal.PublicClientApplication(
        CLIENT_ID, authority=AUTHORITY, token_cache=cache
    )

    result = None
    accounts = app.get_accounts()
    if accounts:
        result = app.acquire_token_silent(SCOPES, account=accounts[0])

    if not result:
        flow = app.initiate_device_flow(scopes=SCOPES)
        if "user_code" not in flow:
            raise RuntimeError(f"[dataverse] Device flow error: {flow}")
        print(f"\n[dataverse] {flow['message']}\n")
        result = app.acquire_token_by_device_flow(flow)

    if "access_token" not in result:
        raise RuntimeError(
            f"[dataverse] Auth failed: {result.get('error_description', result)}"
        )

    TOKEN_CACHE.write_text(cache.serialize(), encoding="utf-8")
    return result["access_token"]


def _api_headers(token: str) -> dict:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "OData-MaxVersion": "4.0",
        "OData-Version": "4.0",
        # Return formatted values for option-set fields (e.g. "OK"/"NOT OK")
        "Prefer": 'odata.include-annotations="OData.Community.Display.V1.FormattedValue"',
    }


def _discover_columns(token: str) -> dict:
    """
    Parse the saved-query FetchXML / LayoutXML to find logical column names
    for Hotels, Q-I, and URL.  Result saved to .dv_columns.json.
    """
    url = (
        f"{DATAVERSE_URL}/api/data/v9.2/savedqueries"
        f"({VIEW_ID})?$select=fetchxml,layoutxml,name"
    )
    resp = requests.get(url, headers=_api_headers(token), timeout=30)
    resp.raise_for_status()
    data = resp.json()

    view_name  = data.get("name", "")
    fetch_xml  = data.get("fetchxml",  "") or ""
    layout_xml = data.get("layoutxml", "") or ""
    print(f"[dataverse] View name: {view_name!r}")

    # ── Parse FetchXML — collect all <attribute name="…"> ─────────────────
    all_attrs = []
    try:
        root = ET.fromstring(fetch_xml)
        for attr in root.iter("attribute"):
            n = attr.get("name", "")
            if n:
                all_attrs.append(n)
    except ET.ParseError:
        pass

    # ── Parse LayoutXML — build {logical_name: display_label} ─────────────
    layout_map: dict[str, str] = {}
    try:
        lroot = ET.fromstring(layout_xml)
        for cell in lroot.iter("cell"):
            name  = cell.get("name",  "")
            label = cell.get("label", "")
            if name:
                layout_map[name] = label
    except ET.ParseError:
        pass

    print(f"[dataverse] Columns in view: {layout_map}")

    # ── Match display labels to Hotels / Q-I / URL ─────────────────────────
    hotels_col = None
    qi_col     = None
    url_col    = None

    for logical, label in layout_map.items():
        ll = label.lower().strip()
        if ll in ("hotels", "hotel"):
            hotels_col = logical
        elif re.fullmatch(r"q[\s\-_]?i", ll):   # "q-i", "qi", "q i", "q_i"
            qi_col = logical
        elif ll == "url":
            url_col = logical

    # Attribute-name fallbacks if layout labels didn't match
    for a in all_attrs:
        al = a.lower()
        if not hotels_col and "hotel" in al:
            hotels_col = a
        if not qi_col and ("_qi" in al or "q_i" in al):
            qi_col = a
        if not url_col and al.endswith("url"):
            url_col = a

    missing = [k for k, v in [("hotels", hotels_col), ("qi", qi_col)] if not v]
    if missing:
        raise RuntimeError(
            f"[dataverse] Could not auto-detect columns: {missing}.\n"
            f"Available layout columns: {layout_map}\n"
            f"Available fetch attributes: {all_attrs}\n"
            "Delete .dv_columns.json and hard-code the correct logical names."
        )

    cols = {"hotels": hotels_col, "qi": qi_col, "url": url_col}
    COLUMNS_FILE.write_text(json.dumps(cols, indent=2), encoding="utf-8")
    print(
        f"[dataverse] Columns saved -> hotels={hotels_col!r}  "
        f"qi={qi_col!r}  url={url_col!r}"
    )
    return cols


def _get_columns(token: str) -> dict:
    if COLUMNS_FILE.exists():
        return json.loads(COLUMNS_FILE.read_text(encoding="utf-8"))
    return _discover_columns(token)


def _norm_url(raw: str) -> str:
    """Normalise URL for comparison: lowercase, strip scheme/www/trailing slash."""
    raw = (raw or "").strip().lower()
    raw = re.sub(r"^https?://", "", raw)
    raw = re.sub(r"^www\.", "", raw)
    raw = raw.rstrip("/")
    return raw


def _norm_name(raw: str) -> str:
    """Normalise hotel name: lowercase, strip punctuation."""
    return re.sub(r"[^a-z0-9]", "", (raw or "").lower())


def get_connectivity_data() -> dict:
    """
    Returns two lookup dicts for matching results from velma_checker:
        {
          "by_url":  { norm_url  -> {"hotel": str, "qi": str|None} },
          "by_name": { norm_name -> {"hotel": str, "qi": str|None} },
        }
    Fetches all records from the Connectivity view.
    Q-I values are the formatted strings ("OK", "NOT OK") when the field is
    an option set, or the raw string value for plain text fields.
    """
    token = _get_access_token()
    cols  = _get_columns(token)

    hotel_col = cols["hotels"]
    qi_col    = cols["qi"]
    url_col   = cols.get("url")

    # Build $select — skip url_col if not found
    select_cols = [hotel_col, qi_col]
    if url_col:
        select_cols.append(url_col)

    by_url:  dict[str, dict] = {}
    by_name: dict[str, dict] = {}

    fetch_url = (
        f"{DATAVERSE_URL}/api/data/v9.2/{ENTITY_SET_NAME}"
        f"?savedQuery={VIEW_ID}"
        f"&$select={','.join(select_cols)}"
        f"&$top=5000"
    )

    while fetch_url:
        resp = requests.get(fetch_url, headers=_api_headers(token), timeout=30)
        resp.raise_for_status()
        data = resp.json()

        for rec in data.get("value", []):
            hotel_raw = rec.get(hotel_col) or ""
            hotel_str = str(hotel_raw).strip()

            # For option-set fields the formatted value is under @OData annotation
            qi_raw  = (
                rec.get(f"{qi_col}@OData.Community.Display.V1.FormattedValue")
                or rec.get(qi_col)
                or None
            )
            qi_str = str(qi_raw).strip() if qi_raw is not None else None

            rec_url = str(rec.get(url_col, "") or "").strip() if url_col else ""

            entry = {"hotel": hotel_str, "qi": qi_str}

            if rec_url:
                by_url[_norm_url(rec_url)] = entry
            if hotel_str:
                by_name[_norm_name(hotel_str)] = entry

        fetch_url = data.get("@odata.nextLink")

    print(f"[dataverse] {len(by_name)} hotel(s) fetched from Connectivity view")
    return {"by_url": by_url, "by_name": by_name}


def lookup_qi(hotel_name: str, hotel_url: str, dv_data: dict) -> str | None:
    """
    Given a hotel name + URL from the Google Sheet and the dv_data dict returned
    by get_connectivity_data(), return the Q-I status string or None if not found.
    URL match is tried first (more reliable), then normalised name match.
    """
    by_url  = dv_data.get("by_url",  {})
    by_name = dv_data.get("by_name", {})

    match = by_url.get(_norm_url(hotel_url))
    if match is None:
        match = by_name.get(_norm_name(hotel_name))

    return match["qi"] if match else None


# ── Standalone test ───────────────────────────────────────────────────────────
if __name__ == "__main__":
    dv = get_connectivity_data()
    print(f"\nBy URL ({len(dv['by_url'])} entries):")
    for k, v in list(dv["by_url"].items())[:10]:
        print(f"  {k!r} -> Q-I={v['qi']!r}")
    print(f"\nBy name ({len(dv['by_name'])} entries):")
    for k, v in list(dv["by_name"].items())[:10]:
        print(f"  {k!r} -> Q-I={v['qi']!r}")
