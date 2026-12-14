"""Raw resources and refined materials used by craft / refine."""

from __future__ import annotations

import re

from albion_profit.catalog import load_items_catalog

# Raw gatherables + refined station outputs (no gear / food / etc.).
RESOURCE_MATERIAL_RE = re.compile(
    r"^T\d+_(FIBER|WOOD|ORE|HIDE|ROCK|CLOTH|PLANKS|METALBAR|LEATHER|STONEBLOCK)"
    r"(_LEVEL\d+@\d+)?$"
)


def is_resource_or_material(item_id: str) -> bool:
    return bool(RESOURCE_MATERIAL_RE.match(item_id or ""))


def list_resource_material_ids(catalog: dict | None = None) -> list[str]:
    """All raw + refined resource item ids from the catalog, stable order."""
    source = catalog if catalog is not None else load_items_catalog()
    return sorted(item_id for item_id in source if is_resource_or_material(item_id))


def prioritize_materials(item_ids: list[str]) -> list[str]:
    """
    Put every resource/material first so even a short/partial scan fills craft prices.
    Any material missing from item_ids is still prepended from the catalog.
    """
    seen = set(item_ids)
    materials = list_resource_material_ids()
    material_set = set(materials)

    head = [item_id for item_id in materials if item_id in seen]
    missing = [item_id for item_id in materials if item_id not in seen]
    tail = [item_id for item_id in item_ids if item_id not in material_set]
    return missing + head + tail
