"""Algerian regional, climatic, seismic, and BPU pricing data loaders."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parent / "data"


@lru_cache(maxsize=1)
def load_wilayas_data() -> dict[str, Any]:
    """Load the 58 Algerian Wilayas dataset."""
    path = DATA_DIR / "wilayas_58.json"
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def load_prices_data() -> dict[str, Any]:
    """Load the Algerian BPU & material price catalog."""
    path = DATA_DIR / "prices_dz_2026.json"
    return json.loads(path.read_text(encoding="utf-8"))


def get_wilaya(query: str) -> dict[str, Any]:
    """Find a Wilaya by code ('16', '06'), French name ('Alger'), or Arabic name ('الجزائر')."""
    q = query.strip()
    q_norm = q.lower().replace("é", "e").replace("è", "e").replace("ï", "i").replace("â", "a")
    wilayas = load_wilayas_data()["wilayas"]

    # Exact code match (normalize '6' -> '06')
    if q.isdigit():
        code = q.zfill(2)
        for w in wilayas:
            if w["code"] == code:
                return w

    for w in wilayas:
        name_fr_norm = (
            w["name_fr"].lower().replace("é", "e").replace("è", "e").replace("ï", "i").replace("â", "a")
        )
        if q_norm == name_fr_norm or q == w["name_ar"]:
            return w

    for w in wilayas:
        name_fr_norm = (
            w["name_fr"].lower().replace("é", "e").replace("è", "e").replace("ï", "i").replace("â", "a")
        )
        if q_norm in name_fr_norm or q in w["name_ar"]:
            return w

    raise ValueError(f"Wilaya introuvable / غير موجودة: '{query}'. Utilisez un code (01-58) ou un nom valide.")


def list_wilayas() -> list[dict[str, Any]]:
    """Return all 58 Wilayas."""
    return load_wilayas_data()["wilayas"]
