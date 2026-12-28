"""daily_config - doc cai dat cua cac viec hang ngay (dict thuan tu form / kich ban, co the thieu khoa hoac la chuoi)."""
from __future__ import annotations

import json
import os
from typing import Any, List, Mapping, Optional, Sequence

_HERE = os.path.dirname(os.path.abspath(__file__))


def ticked(config: Optional[Mapping[str, Any]], key: str, default: bool = False) -> bool:
    value = (config or {}).get(key, default)
    return value.strip().lower() in ("true", "1", "yes") if isinstance(value, str) else bool(value)


def number(config: Optional[Mapping[str, Any]], key: str, default: int, low: int, high: int) -> int:
    try:
        return max(low, min(high, int(float((config or {}).get(key, default)))))
    except (TypeError, ValueError, OverflowError):
        return default


def text(config: Optional[Mapping[str, Any]], key: str, default: str = "", choices: Sequence[str] = ()) -> str:
    value = str((config or {}).get(key) or default).strip()
    return value if not choices or value in choices else default


def names(config: Optional[Mapping[str, Any]], key: str) -> List[str]:
    """Danh sach id; chap nhan ca chuoi "a,b"."""
    value = (config or {}).get(key) or []
    if isinstance(value, str):
        value = value.split(",")
    return [str(v).strip() for v in value if str(v).strip()] if isinstance(value, (list, tuple, set)) else []


def load_json(name: str, default: Any) -> Any:
    """File du lieu o goc du an; thieu hoac hong thi tra lai `default`."""
    try:
        with open(os.path.join(_HERE, name), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return default
    return data if isinstance(data, type(default)) else default
