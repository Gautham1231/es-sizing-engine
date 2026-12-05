"""Shows how many accounts the API login can see. Prints counts and flags only."""
from src.data.diagnose_api import raw_post
from src.data.projectx_client import ProjectXClient


def main():
    client = ProjectXClient()
    for only_active in (True, False):
        status, body, raw = raw_post(
            client, "/api/Account/search", {"onlyActiveAccounts": only_active}
        )
        if body is None:
            print(f"onlyActiveAccounts={only_active}: HTTP {status}, not JSON: {raw}")
            continue
        accounts = body.get("accounts")
        count = len(accounts) if isinstance(accounts, list) else accounts
        print(
            f"onlyActiveAccounts={only_active}: HTTP {status}, success={body.get('success')}, "
            f"errorCode={body.get('errorCode')}, errorMessage={body.get('errorMessage')}, "
            f"accounts={count}"
        )
        for a in accounts or []:
            print(f"    canTrade={a.get('canTrade')} isVisible={a.get('isVisible')}")


if __name__ == "__main__":
    main()
