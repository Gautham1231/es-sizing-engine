import os
import time
from datetime import datetime, timedelta, timezone

import requests
from dotenv import load_dotenv

BASE_URL = "https://api.topstepx.com"
TOKEN_LIFETIME = timedelta(hours=23)  # docs say 24h; refresh early
MAX_BARS = 20_000
BARS_PAUSE_SECONDS = 0.7  # limit is 50 requests per 30 seconds
UNITS = {"s": 1, "m": 2, "h": 3, "d": 4, "w": 5}


class ProjectXError(Exception):
    pass


def to_api_time(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class ProjectXClient:
    def __init__(self, live: bool = False):
        load_dotenv()
        self.username = os.getenv("PROJECTX_USERNAME")
        self.api_key = os.getenv("PROJECTX_API_KEY")
        if not self.username or not self.api_key:
            raise ProjectXError("Missing PROJECTX_USERNAME or PROJECTX_API_KEY in .env")
        self.live = live
        self.session = requests.Session()
        self._token = None
        self._token_time = None

    def _login(self):
        resp = self.session.post(
            f"{BASE_URL}/api/Auth/loginKey",
            json={"userName": self.username, "apiKey": self.api_key},
            headers={"accept": "text/plain"},
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
        if not data.get("success"):
            raise ProjectXError(f"Login failed, errorCode={data.get('errorCode')}")
        self._token = data["token"]
        self._token_time = datetime.now(timezone.utc)

    def _ensure_token(self):
        expired = (
            self._token is None
            or datetime.now(timezone.utc) - self._token_time > TOKEN_LIFETIME
        )
        if expired:
            self._login()

    def _post(self, path: str, payload: dict, retries: int = 5) -> dict:
        for attempt in range(retries):
            self._ensure_token()
            resp = self.session.post(
                f"{BASE_URL}{path}",
                json=payload,
                headers={
                    "Authorization": f"Bearer {self._token}",
                    "accept": "text/plain",
                },
                timeout=30,
            )
            if resp.status_code == 429:
                time.sleep(2 ** attempt)
                continue
            if resp.status_code == 401:
                self._token = None  # force a fresh login on the next attempt
                continue
            resp.raise_for_status()
            data = resp.json()
            if not data.get("success"):
                raise ProjectXError(
                    f"{path} failed, errorCode={data.get('errorCode')}, "
                    f"message={data.get('errorMessage')}"
                )
            return data
        raise ProjectXError(f"{path} failed after {retries} attempts")

    def search_contracts(self, search_text: str) -> list[dict]:
        data = self._post(
            "/api/Contract/search",
            {"searchText": search_text, "live": self.live},
        )
        return data.get("contracts", [])

    def retrieve_bars(
        self,
        contract_id: str,
        start: datetime,
        end: datetime,
        unit: int,
        unit_number: int,
    ) -> list[dict]:
        data = self._post(
            "/api/History/retrieveBars",
            {
                "contractId": contract_id,
                "live": self.live,
                "startTime": to_api_time(start),
                "endTime": to_api_time(end),
                "unit": unit,
                "unitNumber": unit_number,
                "limit": MAX_BARS,
                "includePartialBar": False,
            },
        )
        time.sleep(BARS_PAUSE_SECONDS)
        return data.get("bars") or []

    def search_accounts(self, only_active: bool = True) -> list[dict]:
        data = self._post("/api/Account/search", {"onlyActiveAccounts": only_active})
        return data.get("accounts", [])

    def search_open_positions(self, account_id: int) -> list[dict]:
        data = self._post("/api/Position/searchOpen", {"accountId": account_id})
        return data.get("positions", [])

    def search_trades(self, account_id: int, start: datetime, end: datetime | None = None) -> list[dict]:
        payload = {"accountId": account_id, "startTimestamp": to_api_time(start)}
        if end is not None:
            payload["endTimestamp"] = to_api_time(end)
        return self._post("/api/Trade/search", payload).get("trades", [])
