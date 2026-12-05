"""
Contract helpers: month codes, expiry dates, and ID/name construction.

A contract code is a month letter plus a 2-digit year, e.g. "Z26" = December 2026.
"""
from datetime import date, timedelta

MONTH_CODES = {"F": 1, "G": 2, "H": 3, "J": 4, "K": 5, "M": 6,
               "N": 7, "Q": 8, "U": 9, "V": 10, "X": 11, "Z": 12}


def third_friday(year: int, month: int) -> date:
    """Equity index futures expire on the third Friday of the contract month."""
    first = date(year, month, 1)
    first_friday = first + timedelta(days=(4 - first.weekday()) % 7)  # Friday = 4
    return first_friday + timedelta(days=14)


def contract_expiry(code: str) -> date:
    """'Z26' -> 2026-12-18"""
    return third_friday(2000 + int(code[1:]), MONTH_CODES[code[0].upper()])


def contract_name(symbol: str, code: str) -> str:
    """('ES', 'Z26') -> 'ESZ6'. Matches the cache file names."""
    return f"{symbol}{code[0].upper()}{code[-1]}"


def contract_id(symbol_id: str, code: str) -> str:
    """('F.US.EP', 'Z26') -> 'CON.F.US.EP.Z26'"""
    return f"CON.{symbol_id}.{code.upper()}"


def make_contract(symbol: str, symbol_id: str, code: str) -> dict:
    """The small dict the loader's update_cache expects."""
    return {"id": contract_id(symbol_id, code), "name": contract_name(symbol, code)}
