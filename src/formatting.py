"""formatting.py — Türkçe sayı biçimi (1.234,5). Locale'e bağlı değildir."""
from __future__ import annotations


def tr_num(value, decimals: int = 0) -> str:
    """1234567.891 -> '1.234.568' (decimals=0) / '1.234.567,9' (decimals=1)."""
    try:
        s = f"{float(value):,.{decimals}f}"
    except (TypeError, ValueError):
        return str(value)
    return s.replace(",", "X").replace(".", ",").replace("X", ".")
