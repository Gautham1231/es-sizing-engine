import sys

from src.data.projectx_client import ProjectXClient


def main():
    text = sys.argv[1] if len(sys.argv) > 1 else "ES"
    client = ProjectXClient()
    contracts = client.search_contracts(text)
    print(f"{len(contracts)} contracts returned for '{text}':")
    for c in contracts:
        print(
            f"{c['id']:<22} {c['name']:<8} active={str(c['activeContract']):<5} "
            f"{c['symbolId']:<12} tick={c['tickSize']} tickValue={c['tickValue']}  "
            f"{c['description']}"
        )


if __name__ == "__main__":
    main()
