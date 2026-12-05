"""
Step 1 checker: verifies the whole data-loader setup end to end.

Usage (from the project root):
    python -m src.data.check_step1

Each check prints PASS, WARN or FAIL. A FAIL means something must be fixed
before moving on; a WARN needs a look. Secrets (API key, token) are never printed.
"""
import importlib
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
results = []


def record(status, label, detail=""):
    """Print one result line and remember its status for the final summary."""
    results.append(status)
    print(f"[{status}] {label}" + (f": {detail}" if detail else ""))


def section(title):
    print(f"\n=== {title} ===")


def check_files():
    section("1. Files")
    required = [
        "config/data.yaml", "config/contracts.yaml", "config/accounts.yaml",
        ".env", ".gitignore", "requirements.txt", "pytest.ini",
        "src/data/projectx_client.py", "src/data/loader.py",
        "src/data/discover_contracts.py", "src/data/update_data.py",
        "src/data/verify_data.py", "tests/test_loader.py",
    ]
    for rel in required:
        exists = (ROOT / rel).exists()
        record("PASS" if exists else "FAIL", f"file exists: {rel}")


def check_packages():
    section("2. Packages")
    for name in ["pandas", "numpy", "pyarrow", "requests", "dotenv",
                 "pydantic", "yaml", "plotly", "streamlit", "pytest"]:
        try:
            importlib.import_module(name)
            record("PASS", f"import {name}")
        except ImportError as exc:
            record("FAIL", f"import {name}", str(exc))


def check_config():
    section("3. Config and secrets")
    try:
        config = yaml.safe_load((ROOT / "config" / "data.yaml").read_text())
        missing = [k for k in ("symbols", "timeframes", "initial_history_days") if k not in config]
        if missing:
            record("FAIL", "data.yaml keys", f"missing {missing}")
            return None
        record("PASS", "data.yaml loads", f"symbols={list(config['symbols'])}, "
                                          f"timeframes={config['timeframes']}, live={config.get('live', False)}")
    except Exception as exc:
        record("FAIL", "data.yaml loads", str(exc))
        return None

    try:
        ignore = (ROOT / ".gitignore").read_text()
        for item in (".env", ".venv"):
            record("PASS" if item in ignore else "FAIL", f".gitignore protects {item}")
    except FileNotFoundError:
        record("FAIL", ".gitignore readable")
    return config


def check_login():
    section("4. Login")
    from src.data.projectx_client import ProjectXClient, ProjectXError
    try:
        client = ProjectXClient()
        client._login()
        record("PASS", "login succeeded", "token received (not shown)")
        return True
    except ProjectXError as exc:
        hint = ("errorCode 3 = wrong username/key; 7 = accept agreements on TopstepX; "
                "9 = no API subscription; 10 = API key login disabled")
        record("FAIL", "login", f"{exc}  [{hint}]")
    except Exception as exc:
        record("FAIL", "login", str(exc))
    return False


def probe_search(texts):
    """Search each text with live=False and live=True so we can see which combination returns data."""
    section("5. Contract search probe")
    from src.data.projectx_client import ProjectXClient
    for live in (False, True):
        client = ProjectXClient(live=live)
        for text in texts:
            try:
                contracts = client.search_contracts(text)
            except Exception as exc:
                record("FAIL", f"search '{text}' live={live}", str(exc))
                continue
            record("PASS" if contracts else "WARN", f"search '{text}' live={live}",
                   f"{len(contracts)} contracts")
            for c in contracts[:3]:
                print(f"        {c.get('name'):<8} symbolId={c.get('symbolId')} "
                      f"active={c.get('activeContract')}")


def check_resolve(config):
    """Resolve each configured symbol, trying the configured live flag first, then the opposite."""
    section("6. Contract resolution (uses config/data.yaml)")
    from src.data.loader import resolve_contract
    from src.data.projectx_client import ProjectXClient

    resolved = {}
    configured_live = config.get("live", False)
    for name, spec in config["symbols"].items():
        for live in (configured_live, not configured_live):
            try:
                client = ProjectXClient(live=live)
                contract = resolve_contract(client, spec["search_text"], spec["symbol_id"])
            except Exception as exc:
                last_error = str(exc)
                continue
            if live == configured_live:
                record("PASS", f"{name} resolves", f"{contract['name']} ({contract['id']})")
            else:
                record("WARN", f"{name} resolves only with live={live}",
                       f"{contract['name']}; set 'live: {str(live).lower()}' in config/data.yaml")
            resolved[name] = (client, contract)
            break
        else:
            record("FAIL", f"{name} resolves", last_error)
    return resolved


def check_bars(resolved):
    section("7. Bars download (about 3 days of 5m)")
    from src.data.loader import fetch_bars
    if not resolved:
        record("FAIL", "bars download", "no resolved contract to test with")
        return None
    name, (client, contract) = next(iter(resolved.items()))
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=3)
    try:
        df = fetch_bars(client, contract["id"], "5m", start, end)
    except Exception as exc:
        record("FAIL", f"{name} bars", str(exc))
        return None
    if df.empty:
        record("FAIL", f"{name} bars", "0 bars returned (market closed all 3 days, or no data access)")
        return None
    cols_ok = list(df.columns) == ["timestamp", "open", "high", "low", "close", "volume"]
    record("PASS" if cols_ok else "FAIL", f"{name} bar columns", str(list(df.columns)))
    record("PASS", f"{name} bars", f"{len(df)} bars, {df['timestamp'].min()} -> {df['timestamp'].max()}")
    print(f"        last close: {df['close'].iloc[-1]} (compare to your chart)")
    return name, client, contract


def check_cache(tested):
    section("8. Cache round trip (temporary folder, your data folder is untouched)")
    import src.data.loader as loader
    if not tested:
        record("FAIL", "cache round trip", "skipped because bars check did not pass")
        return
    name, client, contract = tested
    original_dir = loader.DATA_DIR
    try:
        with tempfile.TemporaryDirectory() as tmp:
            loader.DATA_DIR = Path(tmp)
            first = loader.update_cache(client, contract, "5m", 3)
            path = Path(tmp) / f"{contract['name']}_5m.parquet"
            record("PASS" if path.exists() else "FAIL", "parquet file written", path.name)
            second = loader.update_cache(client, contract, "5m", 3)
            no_dups = not second["timestamp"].duplicated().any()
            record("PASS" if no_dups else "FAIL", "no duplicates after second run")
            record("PASS" if len(second) >= len(first) else "FAIL",
                   "second run kept all bars", f"{len(first)} -> {len(second)}")
    except Exception as exc:
        record("FAIL", "cache round trip", str(exc))
    finally:
        loader.DATA_DIR = original_dir


def check_pytest():
    section("9. Offline tests (pytest)")
    proc = subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=ROOT,
                          capture_output=True, text=True)
    tail = "\n".join((proc.stdout + proc.stderr).strip().splitlines()[-6:])
    if "no tests ran" in proc.stdout:
        record("FAIL", "pytest", "no tests ran: tests/test_loader.py is missing or empty")
    elif proc.returncode == 0:
        record("PASS", "pytest", proc.stdout.strip().splitlines()[-1])
    else:
        record("FAIL", "pytest", "see output below")
    print(tail)


def main():
    check_files()
    check_packages()
    config = check_config()
    if config is None:
        print("\nStopping early: fix config/data.yaml first.")
        sys.exit(1)

    if check_login():
        texts = sorted({spec["search_text"] for spec in config["symbols"].values()} | {"NQ"})
        probe_search(texts)
        resolved = check_resolve(config)
        tested = check_bars(resolved)
        check_cache(tested)
    else:
        print("\nSkipping search, bars and cache checks until login works.")

    check_pytest()

    print(f"\nSummary: {results.count('PASS')} pass, {results.count('WARN')} warn, "
          f"{results.count('FAIL')} fail")
    sys.exit(1 if "FAIL" in results else 0)


if __name__ == "__main__":
    main()
