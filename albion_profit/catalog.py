"""Item catalog loading and metadata."""

from __future__ import annotations

import gzip
import json
from functools import lru_cache

import requests
from psycopg2.extras import execute_values

from albion_profit.config import get_settings
from albion_profit.db import db_cursor, get_connection, put_connection


def build_icon_url(item_id: str) -> str:
    return f"https://render.albiononline.com/v1/item/{item_id}.png?size=64"


def ensure_items_loaded() -> None:
    """Fill/update albion.items from gzip catalog when empty or untranslated."""
    settings = get_settings()
    path = settings.compressed_items_file
    if not path.exists():
        return

    try:
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute("SELECT COUNT(*) FROM albion.items WHERE name = item_id")
            untranslated = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM albion.items")
            count = cur.fetchone()[0]
            if count > 0 and untranslated <= 100:
                cur.close()
                return

            with gzip.open(path, "rt", encoding="utf-8") as f:
                items_data = json.load(f)

            records = []
            for k, v in items_data.items():
                if isinstance(v, dict):
                    ru = v.get("ru", k)
                    en = v.get("en", k)
                elif isinstance(v, list):
                    ru = v[0] if v else k
                    en = v[1] if len(v) > 1 else k
                else:
                    ru = v or k
                    en = k
                records.append((k, ru, en, 0, 1.0))

            execute_values(
                cur,
                """
                INSERT INTO albion.items (item_id, name, name_en, tier, weight, updated_at)
                VALUES %s
                ON CONFLICT (item_id) DO UPDATE SET
                    name = EXCLUDED.name,
                    name_en = COALESCE(EXCLUDED.name_en, albion.items.name_en),
                    updated_at = NOW()
                """,
                records,
                template="(%s, %s, %s, %s, %s, NOW())",
                page_size=2000,
            )
            conn.commit()
            print(f"[*] Каталог предметов обновлён: {len(records)} записей.")
            cur.close()
        finally:
            put_connection(conn)
    except Exception:
        pass


def _entry_from_dump(entry: dict) -> tuple[str, dict] | None:
    unique_name = entry.get("UniqueName")
    if not unique_name:
        return None
    localized = entry.get("LocalizedNames") or {}
    return unique_name, {
        "name_ru": localized.get("RU-RU") or localized.get("EN-US") or unique_name,
        "name_en": localized.get("EN-US") or unique_name,
        "icon_url": build_icon_url(unique_name),
    }


def _load_from_gzip() -> dict:
    settings = get_settings()
    path = settings.compressed_items_file
    if not path.exists():
        return {}
    catalog = {}
    with gzip.open(path, "rt", encoding="utf-8") as f:
        loaded = json.load(f)
    for k, v in loaded.items():
        if isinstance(v, dict):
            ru = v.get("ru") or k
            en = v.get("en") or k
        elif isinstance(v, list):
            ru = v[0] if len(v) > 0 else k
            en = v[1] if len(v) > 1 else k
        else:
            ru = v if v and v != k else k
            en = k
        catalog[k] = {
            "name_ru": ru,
            "name_en": en,
            "icon_url": build_icon_url(k),
        }
    return catalog


def _load_from_github() -> dict:
    settings = get_settings()
    catalog = {}
    response = requests.get(settings.albion_items_data_url, timeout=8)
    response.raise_for_status()
    for entry in response.json():
        parsed = _entry_from_dump(entry)
        if parsed:
            catalog[parsed[0]] = parsed[1]
    return catalog


def _load_from_db() -> dict:
    catalog = {}
    try:
        with db_cursor() as cur:
            cur.execute("SELECT item_id, name FROM albion.items")
            for item_id, name in cur.fetchall():
                catalog[item_id] = {
                    "name_ru": name if name and name != item_id else item_id,
                    "name_en": item_id,
                    "icon_url": build_icon_url(item_id),
                }
    except Exception:
        pass
    return catalog


@lru_cache(maxsize=1)
def load_items_catalog() -> dict:
    """Load RU/EN catalog. Prefer local gzip, then DB, then GitHub dump."""
    # Prefer gzip for normal runtime (fast, offline)
    catalog = _load_from_gzip()
    if catalog:
        return catalog

    ensure_items_loaded()
    catalog = _load_from_db()
    if catalog:
        return catalog

    try:
        catalog = _load_from_github()
        if catalog:
            return catalog
    except Exception:
        pass

    return {}


def get_item_meta(item_id: str) -> dict:
    catalog = load_items_catalog()
    return catalog.get(
        item_id,
        {
            "name_ru": item_id,
            "name_en": item_id,
            "icon_url": build_icon_url(item_id),
        },
    )


def search_catalog(q: str | None = None, limit: int = 50) -> list[dict]:
    catalog = load_items_catalog()
    needle = q.lower().strip() if q else None
    rows = []
    for item_id, meta in catalog.items():
        if needle:
            searchable = f"{item_id} {meta['name_ru']} {meta['name_en']}".lower()
            if needle not in searchable:
                continue
        rows.append(
            {
                "item_id": item_id,
                "name_ru": meta["name_ru"],
                "name_en": meta["name_en"],
                "icon_url": meta["icon_url"],
            }
        )
        if needle and len(rows) >= limit:
            break
    if not needle:
        rows.sort(key=lambda x: x["item_id"])
        rows = rows[:limit]
    else:
        # Prefer exact / prefix matches
        rows.sort(
            key=lambda x: (
                0 if x["item_id"].lower() == needle else 1,
                0 if x["name_ru"].lower().startswith(needle) else 1,
                x["item_id"],
            )
        )
        rows = rows[:limit]
    return rows


def resolve_item_id(query: str) -> str:
    """Resolve RU/EN name or raw id to item_id."""
    q = query.strip()
    if not q:
        return q
    catalog = load_items_catalog()
    if q in catalog:
        return q
    lower = q.lower()
    for item_id, meta in catalog.items():
        if item_id.lower() == lower:
            return item_id
        if meta["name_ru"].lower() == lower or meta["name_en"].lower() == lower:
            return item_id
    # partial fallback
    matches = search_catalog(q, limit=1)
    if matches:
        return matches[0]["item_id"]
    return q
