"""
API diagnostic: prints what the server actually replies, to find out why
contract search returns nothing. Never prints your key or token.

Usage:  python -m src.data.diagnose_api
"""
import time
from datetime import datetime, timedelta, timezone

from src.data.projectx_client import BASE_URL, ProjectXClient, to_api_time


def raw_post(client, path, payload):
    """POST and return (http_status, parsed_json_or_None, raw_text) without any error handling."""
    client._ensure_token()
    resp = client.session.post(
        f"{BASE_URL}{path}",
        json=payload,
        headers={"Authorization": f"Bearer {client._token}", "accept": "text/plain"},
        timeout=30,
    )
    try:
        body = resp.json()
    except ValueError:
        body = None
    return resp.status_code, body, resp.text[:300]


def describe(label, status, body, raw, list_key):
    if body is None:
        print(f"{label}: HTTP {status}, reply is not JSON: {raw}")
        return None
    items = body.get(list_key)
    count = len(items) if isinstance(items, list) else items
    print(
        f"{label}: HTTP {status}, success={body.get('success')}, "
        f"errorCode={body.get('errorCode')}, errorMessage={body.get('errorMessage')}, "
        f"{list_key}={count}"
    )
    return items


def main():
    client = ProjectXClient()

    print("=== A. Contract search ===")
    for live in (False, True):
        for text in ("ES", "MES", "NQ"):
            status, body, raw = raw_post(client, "/api/Contract/search",
                                         {"searchText": text, "live": live})
            describe(f"search '{text}' live={live}", status, body, raw, "contracts")

    print("\n=== B. List available contracts ===")
    for live in (False, True):
        status, body, raw = raw_post(client, "/api/Contract/available", {"live": live})
        items = describe(f"available live={live}", status, body, raw, "contracts")
        for c in items or []:
            if c.get("symbolId") in ("F.US.EP", "F.US.MES", "F.US.ENQ", "F.US.MNQ"):
                print(f"    {c['id']}  {c['name']}  active={c['activeContract']}  {c['description']}")

    print("\n=== C. Bars with guessed contract IDs (skips search) ===")
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=3)
    for contract_id in ("CON.F.US.EP.Z26", "CON.F.US.MES.Z26"):
        for live in (False, True):
            status, body, raw = raw_post(client, "/api/History/retrieveBars", {
                "contractId": contract_id, "live": live,
                "startTime": to_api_time(start), "endTime": to_api_time(end),
                "unit": 2, "unitNumber": 5, "limit": 50, "includePartialBar": False,
            })
            bars = describe(f"bars {contract_id} live={live}", status, body, raw, "bars")
            if bars:
                newest = bars[0]
                print(f"    newest bar: t={newest['t']} close={newest['c']}")
            time.sleep(0.7)


if __name__ == "__main__":
    main()
