"""Resource refining: all trees, return rate, station fee, profit."""

from __future__ import annotations

import math
from dataclasses import dataclass

MARKET_TAX = 6.5
# Royal city 18% + specialty 40%. Focus adds 59%.
CITY_BONUS = 58
FOCUS_BONUS = 59
RAW_COUNTS = {2: 1, 3: 2, 4: 2, 5: 3, 6: 4, 7: 5, 8: 5}


@dataclass(frozen=True)
class RefineTree:
    key: str
    label_ru: str
    raw_kind: str
    refined_kind: str
    bonus_city: str
    # Stone: no enchanted blocks; enchant multiplies plain block output.
    is_stone: bool = False
    max_enchant: int = 4


TREES: dict[str, RefineTree] = {
    "cloth": RefineTree("cloth", "Ткань", "FIBER", "CLOTH", "Lymhurst"),
    "planks": RefineTree("planks", "Доски", "WOOD", "PLANKS", "Fort Sterling"),
    "metalbar": RefineTree("metalbar", "Слитки", "ORE", "METALBAR", "Thetford"),
    "leather": RefineTree("leather", "Кожа", "HIDE", "LEATHER", "Martlock"),
    "stone": RefineTree(
        "stone",
        "Блоки",
        "ROCK",
        "STONEBLOCK",
        "Bridgewatch",
        is_stone=True,
        max_enchant=3,
    ),
}

# Aliases for API convenience
TREE_ALIASES = {
    "fiber": "cloth",
    "wood": "planks",
    "ore": "metalbar",
    "hide": "leather",
    "rock": "stone",
    "stoneblock": "stone",
}


def resolve_tree_key(key: str) -> str:
    k = (key or "").strip().lower()
    k = TREE_ALIASES.get(k, k)
    if k not in TREES:
        raise KeyError(k)
    return k


def get_tree(key: str) -> RefineTree:
    return TREES[resolve_tree_key(key)]


def list_trees() -> list[dict]:
    return [
        {
            "key": t.key,
            "label_ru": t.label_ru,
            "raw_kind": t.raw_kind,
            "refined_kind": t.refined_kind,
            "bonus_city": t.bonus_city,
            "is_stone": t.is_stone,
            "max_enchant": t.max_enchant,
        }
        for t in TREES.values()
    ]


def return_rate(use_focus: bool) -> float:
    """Resource return rate in the specialty royal city."""
    bonus = CITY_BONUS + (FOCUS_BONUS if use_focus else 0)
    return 1 - 1 / (1 + bonus / 100)


def return_rate_percent(use_focus: bool) -> float:
    return round(return_rate(use_focus) * 100, 1)


def resource_id(kind: str, tier: int, enchant: int) -> str:
    base = f"T{tier}_{kind}"
    if enchant <= 0:
        return base
    return f"{base}_LEVEL{enchant}@{enchant}"


def enchants_for(tree: RefineTree, tier: int) -> tuple[int, ...]:
    if tier < 4:
        return (0,)
    return tuple(range(0, tree.max_enchant + 1))


def raw_count(tier: int) -> int:
    return RAW_COUNTS[tier]


def output_count(tree: RefineTree, enchant: int) -> int:
    if tree.is_stone:
        return 2 ** max(0, enchant)
    return 1


def lower_refined_id(tree: RefineTree, tier: int, enchant: int) -> str | None:
    """
    Lower refined input.
    Non-stone: T4.x uses plain T3.0; from T5 lower matches enchant.
    Stone: always plain STONEBLOCK of tier-1 (count = output_count).
    """
    if tier <= 2:
        return None
    if tree.is_stone:
        return resource_id(tree.refined_kind, tier - 1, 0)
    if tier == 4:
        return resource_id(tree.refined_kind, 3, 0)
    return resource_id(tree.refined_kind, tier - 1, enchant)


def lower_count(tree: RefineTree, enchant: int, needs_lower: bool) -> int:
    if not needs_lower:
        return 0
    if tree.is_stone:
        return output_count(tree, enchant)
    return 1


def ceil_lower_needed(raw_qty: int | float, raw_per_craft: int, lower_per_craft: int) -> int | None:
    """
    How many lower refined pieces to buy for `raw_qty` of raw.
    Always rounds up so the batch never runs short.
    """
    qty = float(raw_qty or 0)
    if qty <= 0 or raw_per_craft <= 0 or lower_per_craft <= 0:
        return None
    return int(math.ceil(qty * lower_per_craft / raw_per_craft))


def station_fee(tier: int, enchant: int, usage_fee: float) -> int:
    """Silver charged by the station. T2 is free. usage_fee is silver per 100 nutrition."""
    if tier <= 2 or usage_fee <= 0:
        return 0
    amount = (usage_fee / 1000) * 18 * (2 ** (tier - 4 + enchant))
    return int(round(amount))


def recipes_for(tree_key: str) -> list[dict]:
    tree = get_tree(tree_key)
    recipes = []
    for tier in range(2, 9):
        for enchant in enchants_for(tree, tier):
            lower_id = lower_refined_id(tree, tier, enchant)
            out_n = output_count(tree, enchant)
            recipes.append(
                {
                    "tier": tier,
                    "enchant": enchant,
                    "label": f"T{tier}.{enchant}",
                    "item_id": resource_id(tree.refined_kind, tier, 0 if tree.is_stone else enchant),
                    "raw_item_id": resource_id(tree.raw_kind, tier, enchant),
                    "raw_count": raw_count(tier),
                    "lower_item_id": lower_id,
                    "lower_count": lower_count(tree, enchant, lower_id is not None),
                    "output_count": out_n,
                }
            )
    return recipes


# --- Backward-compatible cloth helpers ---

def cloth_recipes() -> list[dict]:
    rows = recipes_for("cloth")
    for row in rows:
        row["fiber_item_id"] = row["raw_item_id"]
        row["fiber_count"] = row["raw_count"]
    return rows


def lower_cloth_id(tier: int, enchant: int) -> str | None:
    return lower_refined_id(get_tree("cloth"), tier, enchant)


def refine_profit(
    *,
    raw_price: float | None = None,
    raw_count: int = 1,
    lower_price: float | None = None,
    lower_count: int = 0,
    sell_price: float | None = None,
    output_count: int = 1,
    tier: int,
    enchant: int,
    usage_fee: float,
    use_focus: bool,
    tax_rate: float = MARKET_TAX,
    # legacy cloth kwargs
    fiber_price: float | None = None,
    fiber_count: int | None = None,
    needs_lower: bool | None = None,
) -> dict | None:
    if fiber_price is not None and raw_price is None:
        raw_price = fiber_price
    if fiber_count is not None:
        raw_count = fiber_count
    if needs_lower is False:
        lower_count = 0
    elif needs_lower is True and lower_count <= 0:
        lower_count = 1

    if raw_price is None or raw_price <= 0 or sell_price is None or sell_price <= 0:
        return None
    if lower_count > 0 and (lower_price is None or lower_price <= 0):
        return None

    rrr = return_rate(use_focus)
    materials = float(raw_price) * raw_count
    if lower_count > 0:
        materials += float(lower_price) * lower_count
    material_cost = materials * (1 - rrr)
    fee = station_fee(tier, enchant, usage_fee)
    revenue = float(sell_price) * output_count * (1 - tax_rate / 100)
    profit = revenue - material_cost - fee
    cost = material_cost + fee
    roi = (profit / cost * 100) if cost > 0 else 0.0
    return {
        "material_cost": int(round(material_cost)),
        "station_fee": fee,
        "revenue": int(round(revenue)),
        "profit": int(round(profit)),
        "roi": round(roi, 2),
        "output_count": output_count,
    }
