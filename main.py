"""Entry point for Albion Profit Calculator."""

from __future__ import annotations

import sys

try:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

from albion_profit.app import app, create_app
from albion_profit.catalog import build_icon_url, get_item_meta, load_items_catalog
from albion_profit.config import get_settings
from albion_profit.profit import calculate_profit

# Backwards-compatible exports for tests / scripts
_settings = get_settings()
CITY_MAP = _settings.city_map
ALBION_LOCATIONS = _settings.albion_locations

__all__ = [
    "app",
    "create_app",
    "calculate_profit",
    "build_icon_url",
    "get_item_meta",
    "load_items_catalog",
    "CITY_MAP",
    "ALBION_LOCATIONS",
]


if __name__ == "__main__":
    import uvicorn

    try:
        from init_db import init_database

        init_database(auto_create=True)
    except Exception as e:
        print(f"[!] Предупреждение при автоинициализации БД: {e}")

    host = _settings.app_host
    port = _settings.app_port

    print("=" * 60)
    print("[*] Albion Profit Calculator")
    print("=" * 60)
    print(f"[*] Web UI:   http://localhost:{port}")
    print(f"[*] API Docs: http://localhost:{port}/docs")
    print("=" * 60)
    uvicorn.run("main:app", host=host, port=port, reload=False)
