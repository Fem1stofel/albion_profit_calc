"""HTTP API routes."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from albion_profit.albion_client import (
    AlbionApiError,
    extract_city_quotes,
    fetch_history_averages,
    fetch_prices,
)
from albion_profit.catalog import get_item_meta, resolve_item_id, search_catalog
from albion_profit.config import get_settings
from albion_profit.db import db_cursor, get_connection, put_connection
from albion_profit.profit import calculate_profit
from albion_profit.refine import (
    get_tree,
    list_trees,
    recipes_for,
    refine_profit,
    resolve_tree_key,
    return_rate_percent,
)
from albion_profit import scan as scan_service

router = APIRouter()


@router.get("/health")
def health_check():
    try:
        with db_cursor() as cur:
            cur.execute("SELECT current_database()")
            db_name = cur.fetchone()[0]
            try:
                cur.execute("SELECT * FROM albion.v_market_stats")
                cols = [d[0] for d in cur.description]
                stats = dict(zip(cols, cur.fetchone()))
            except Exception:
                cur.execute("SELECT COUNT(*) FROM albion.market_orders WHERE price > 0")
                stats = {"orders_with_price": cur.fetchone()[0]}
        return {
            "status": "ok",
            "database": db_name,
            "orders": stats.get("orders_with_price", 0),
            "stats": stats,
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}


@router.get("/locations")
def get_locations():
    try:
        with db_cursor() as cur:
            cur.execute(
                """
                SELECT id, name, region, tax_rate
                FROM albion.locations
                WHERE id IN (4, 5, 6, 7, 8, 9, 10)
                ORDER BY id
                """
            )
            locations = [
                {"id": r[0], "name": r[1], "region": r[2], "tax_rate": float(r[3])}
                for r in cur.fetchall()
            ]
        return {"locations": locations}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e


def _best_price(quotes: dict, item_id: str, location_id: int, order_type: str) -> int | None:
    price = quotes.get((item_id, location_id, order_type))
    if price is None or price <= 0:
        return None
    return int(price)


@router.get("/refine/trees")
def refine_trees():
    """Available refining trees (cloth, planks, metalbar, leather, stone)."""
    return {"trees": list_trees()}


def _refine_tree_response(
    tree_key: str,
    *,
    raw_city: int,
    sell_city: int,
    station_fee: float,
):
    settings = get_settings()
    try:
        tree = get_tree(tree_key)
    except KeyError as e:
        raise HTTPException(
            status_code=404,
            detail=f"Неизвестное дерево переработки: {tree_key}",
        ) from e

    if tree.bonus_city not in settings.city_map:
        raise HTTPException(status_code=500, detail=f"Город {tree.bonus_city} не настроен")
    refine_city_id = settings.city_map[tree.bonus_city]
    recipes = recipes_for(tree.key)

    item_ids = []
    for recipe in recipes:
        item_ids.append(recipe["item_id"])
        item_ids.append(recipe["raw_item_id"])
        if recipe["lower_item_id"]:
            item_ids.append(recipe["lower_item_id"])
    item_ids = list(dict.fromkeys(item_ids))
    location_ids = list({raw_city, sell_city, refine_city_id})

    try:
        with db_cursor() as cur:
            cur.execute(
                """
                SELECT id, name, tax_rate
                FROM albion.locations
                WHERE id = ANY(%s)
                """,
                (location_ids,),
            )
            cities = {row[0]: {"name": row[1], "tax_rate": float(row[2])} for row in cur.fetchall()}
            if raw_city not in cities or sell_city not in cities or refine_city_id not in cities:
                raise HTTPException(status_code=400, detail="Неизвестный город")

            cur.execute(
                """
                SELECT item_id, location_id, order_type, price
                FROM albion.market_orders
                WHERE item_id = ANY(%s)
                  AND location_id = ANY(%s)
                  AND price > 0
                """,
                (item_ids, location_ids),
            )
            quotes = {(row[0], row[1], row[2]): row[3] for row in cur.fetchall()}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e

    needed_history: set[str] = set()
    for recipe in recipes:
        if not _best_price(quotes, recipe["raw_item_id"], raw_city, "sell"):
            needed_history.add(recipe["raw_item_id"])
        lower_id = recipe["lower_item_id"]
        if lower_id and not _best_price(quotes, lower_id, refine_city_id, "sell"):
            needed_history.add(lower_id)
        if not _best_price(quotes, recipe["item_id"], sell_city, "sell"):
            needed_history.add(recipe["item_id"])

    history_src: dict[tuple[str, int], str] = {}
    if needed_history:
        city_names = [cities[i]["name"] for i in location_ids]
        name_to_id = {cities[i]["name"]: i for i in location_ids}
        try:
            averages = fetch_history_averages(sorted(needed_history), city_names)
        except Exception:
            averages = {}
        for (item_id, city_name), avg in averages.items():
            loc_id = name_to_id.get(city_name)
            if not loc_id or avg <= 0:
                continue
            key = (item_id, loc_id, "sell")
            if key not in quotes:
                quotes[key] = avg
                history_src[(item_id, loc_id)] = "history"

    tax_rate = cities[sell_city]["tax_rate"]
    rows = []
    for recipe in recipes:
        raw_price = _best_price(quotes, recipe["raw_item_id"], raw_city, "sell")
        lower_id = recipe["lower_item_id"]
        lower_price = _best_price(quotes, lower_id, refine_city_id, "sell") if lower_id else None
        sell_list = _best_price(quotes, recipe["item_id"], sell_city, "sell")
        if sell_list:
            sell_price = sell_list
            sell_mode = (
                "history"
                if (recipe["item_id"], sell_city) in history_src
                else "listing"
            )
        else:
            sell_price, sell_mode = None, None

        raw_source = (
            "history"
            if (recipe["raw_item_id"], raw_city) in history_src
            else ("live" if raw_price else None)
        )
        lower_source = None
        if lower_id and lower_price:
            lower_source = (
                "history"
                if (lower_id, refine_city_id) in history_src
                else "live"
            )

        meta = get_item_meta(recipe["item_id"])
        common = dict(
            raw_price=raw_price,
            raw_count=recipe["raw_count"],
            lower_price=lower_price,
            lower_count=recipe["lower_count"],
            sell_price=sell_price,
            output_count=recipe["output_count"],
            tier=recipe["tier"],
            enchant=recipe["enchant"],
            usage_fee=station_fee,
            tax_rate=tax_rate,
        )
        row = {
            **recipe,
            "name_ru": meta["name_ru"],
            "name_en": meta["name_en"],
            "icon_url": meta["icon_url"],
            "raw_price": raw_price,
            "lower_price": lower_price,
            "sell_price": sell_price,
            "sell_mode": sell_mode,
            "raw_source": raw_source,
            "lower_source": lower_source,
            # cloth UI aliases
            "fiber_item_id": recipe["raw_item_id"],
            "fiber_count": recipe["raw_count"],
            "fiber_price": raw_price,
            "fiber_source": raw_source,
            "no_focus": refine_profit(**common, use_focus=False),
            "focus": refine_profit(**common, use_focus=True),
        }
        rows.append(row)

    return {
        "tree": tree.key,
        "label_ru": tree.label_ru,
        "is_stone": tree.is_stone,
        "max_enchant": tree.max_enchant,
        "refine_city": cities[refine_city_id]["name"],
        "raw_city": cities[raw_city]["name"],
        "fiber_city": cities[raw_city]["name"],
        "sell_city": cities[sell_city]["name"],
        "station_fee": station_fee,
        "tax_rate": tax_rate,
        "rrr_no_focus": return_rate_percent(False),
        "rrr_focus": return_rate_percent(True),
        "history_filled": len(history_src),
        "count": len(rows),
        "rows": rows,
    }


@router.get("/refine/{tree}")
def refine_by_tree(
    tree: str,
    raw_city: int | None = Query(None, description="Город покупки сырья"),
    fiber_city: int | None = Query(None, description="Alias raw_city (cloth)"),
    sell_city: int = Query(..., description="Город продажи готового материала"),
    station_fee: float = Query(0, ge=0, le=10000, description="Плата станка, серебро за 100 питания"),
):
    """Переработка в бонус-городе дерева. Нижний материал тоже только там."""
    try:
        tree_key = resolve_tree_key(tree)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=f"Неизвестное дерево: {tree}") from e

    buy_city = raw_city if raw_city is not None else fiber_city
    if buy_city is None:
        raise HTTPException(status_code=400, detail="Укажи raw_city (или fiber_city)")

    return _refine_tree_response(
        tree_key,
        raw_city=buy_city,
        sell_city=sell_city,
        station_fee=station_fee,
    )


@router.get("/items-catalog")
def get_items_catalog(
    q: Optional[str] = Query(None, description="Поиск по ID или названию"),
    limit: int = Query(50, ge=1, le=500, description="Максимум элементов"),
):
    rows = search_catalog(q=q, limit=limit)
    return {"count": len(rows), "items": rows}


@router.get("/items-resolve")
def items_resolve(q: str = Query(..., min_length=1)):
    item_id = resolve_item_id(q)
    meta = get_item_meta(item_id)
    return {"item_id": item_id, **meta}


@router.get("/transport-routes")
def get_transport_routes(
    from_location: int = Query(..., description="ID города покупки"),
    to_location: int = Query(..., description="ID города продажи"),
    min_profit: int = Query(0, description="Минимальная прибыль за шт"),
    min_roi: float = Query(0, description="Минимальный % прибыли (ROI)"),
    sort_by: str = Query("profit", description="profit | percent"),
    limit: int = Query(50, ge=1, le=500, description="Максимум результатов"),
):
    """
    Арбитраж из кэша БД (листинг, не мгновенка):
    покупка = sell-ордер в from (купил сразу у продавцов),
    продажа = sell-ордер в to (ориентир выставления, ждём покупателя).
    """
    if from_location == to_location:
        raise HTTPException(status_code=400, detail="Города должны быть разными")

    try:
        with db_cursor() as cur:
            cur.execute(
                """
                SELECT
                    b.item_id,
                    i.name,
                    i.tier,
                    i.weight,
                    b.price AS buy_price,
                    b.quantity AS buy_quantity,
                    s.price AS sell_price,
                    s.quantity AS sell_quantity,
                    l1.name AS from_city,
                    l2.name AS to_city,
                    l2.tax_rate AS tax_rate,
                    'listing' AS mode
                FROM albion.market_orders b
                JOIN albion.market_orders s ON b.item_id = s.item_id
                JOIN albion.items i ON b.item_id = i.item_id
                JOIN albion.locations l1 ON b.location_id = l1.id
                JOIN albion.locations l2 ON s.location_id = l2.id
                WHERE b.location_id = %s
                  AND s.location_id = %s
                  AND b.order_type = 'sell'
                  AND s.order_type = 'sell'
                  AND b.price > 0
                  AND s.price > 0
                  AND b.price < s.price
                ORDER BY (s.price - b.price) DESC
                LIMIT %s
                """,
                (from_location, to_location, max(limit * 5, 500)),
            )
            rows = cur.fetchall()

        results = []
        for row in rows:
            (
                item_id,
                name,
                tier,
                weight,
                buy_price,
                buy_qty,
                sell_price,
                sell_qty,
                from_city,
                to_city,
                tax_rate,
                mode,
            ) = row
            item_meta = get_item_meta(item_id)
            max_quantity = min(buy_qty or 0, sell_qty or 0) or 1
            profit = calculate_profit(buy_price, sell_price, float(tax_rate))
            if profit["net_profit"] < min_profit:
                continue
            if profit["roi_percent"] < min_roi:
                continue
            results.append(
                {
                    "item_id": item_id,
                    "name": item_meta["name_ru"] if name == item_id else name,
                    "name_ru": item_meta["name_ru"],
                    "name_en": item_meta["name_en"],
                    "icon_url": item_meta["icon_url"],
                    "tier": tier,
                    "weight": float(weight),
                    "buy_price": buy_price,
                    "sell_price": sell_price,
                    "max_quantity": max_quantity,
                    "total_profit": profit["net_profit"] * max_quantity,
                    "profit_per_item": profit["net_profit"],
                    "roi": profit["roi_percent"],
                    "from_city": from_city,
                    "to_city": to_city,
                    "tax_rate": float(tax_rate),
                    "mode": mode,
                }
            )

        if sort_by == "percent":
            results.sort(key=lambda r: r["roi"], reverse=True)
        else:
            results.sort(key=lambda r: r["profit_per_item"], reverse=True)
        results = results[:limit]

        return {"routes": results, "count": len(results)}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e


@router.get("/analyze-item/{item_id}")
def analyze_item(item_id: str):
    """Live price fetch + route calc for one item."""
    resolved = resolve_item_id(item_id)
    item_meta = get_item_meta(resolved)
    settings = get_settings()

    try:
        grouped = fetch_prices([resolved])
    except AlbionApiError as e:
        code = 504 if "Таймаут" in e.message or "подключ" in e.message.lower() else 502
        if e.status_code == 404:
            code = 404
        raise HTTPException(status_code=code, detail=e.message) from e

    rows = grouped.get(resolved, [])
    if not rows:
        raise HTTPException(status_code=404, detail="Предмет не найден в API Albion или нет актуальных цен")

    quotes = extract_city_quotes(rows)

    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO albion.items (item_id, name, name_en, tier, weight, updated_at)
            VALUES (%s, %s, %s, %s, %s, NOW())
            ON CONFLICT (item_id) DO UPDATE SET
                name = EXCLUDED.name,
                name_en = COALESCE(EXCLUDED.name_en, albion.items.name_en),
                updated_at = NOW()
            """,
            (resolved, item_meta["name_ru"], item_meta["name_en"], 0, 1.0),
        )
        for q in quotes:
            if q["sell_price"] > 0:
                cur.execute(
                    """
                    INSERT INTO albion.market_orders (item_id, location_id, order_type, price, quantity, observed_at)
                    VALUES (%s, %s, 'sell', %s, %s, NOW())
                    ON CONFLICT (item_id, location_id, order_type)
                    DO UPDATE SET price = EXCLUDED.price, quantity = EXCLUDED.quantity, observed_at = NOW()
                    """,
                    (resolved, q["location_id"], q["sell_price"], q["sell_volume"]),
                )
            if q["buy_price"] > 0:
                cur.execute(
                    """
                    INSERT INTO albion.market_orders (item_id, location_id, order_type, price, quantity, observed_at)
                    VALUES (%s, %s, 'buy', %s, %s, NOW())
                    ON CONFLICT (item_id, location_id, order_type)
                    DO UPDATE SET price = EXCLUDED.price, quantity = EXCLUDED.quantity, observed_at = NOW()
                    """,
                    (resolved, q["location_id"], q["buy_price"], q["buy_volume"]),
                )
        conn.commit()
        cur.close()
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=500, detail=f"Ошибка БД: {e}") from e
    finally:
        put_connection(conn)

    # Listing routes: buy at sell_min in A, list near sell_min in B (wait for buyer)
    routes = []
    for buy_city in quotes:
        if buy_city["sell_price"] <= 0:
            continue
        for sell_city in quotes:
            if buy_city["location_id"] == sell_city["location_id"]:
                continue
            sell_rev = sell_city["sell_price"]
            if sell_rev <= 0 or sell_rev <= buy_city["sell_price"]:
                continue
            profit = calculate_profit(buy_city["sell_price"], sell_rev)
            if profit["net_profit"] <= 0:
                continue
            max_qty = buy_city["sell_volume"] or 1
            routes.append(
                {
                    "item_id": resolved,
                    "name": item_meta["name_ru"],
                    "name_ru": item_meta["name_ru"],
                    "name_en": item_meta["name_en"],
                    "icon_url": item_meta["icon_url"],
                    "from_city": buy_city["city"],
                    "to_city": sell_city["city"],
                    "from_location_id": buy_city["location_id"],
                    "to_location_id": sell_city["location_id"],
                    "buy_price": buy_city["sell_price"],
                    "sell_price": sell_rev,
                    "profit_per_item": profit["net_profit"],
                    "roi": profit["roi_percent"],
                    "max_quantity": max_qty,
                    "total_profit": profit["net_profit"] * max_qty,
                    "gross_profit": profit["gross_profit"],
                    "tax": profit["tax"],
                    "mode": "listing",
                }
            )

    routes.sort(key=lambda x: x["total_profit"], reverse=True)

    return {
        "success": True,
        "item_id": resolved,
        "item_name": item_meta["name_ru"],
        "item_name_ru": item_meta["name_ru"],
        "item_name_en": item_meta["name_en"],
        "icon_url": item_meta["icon_url"],
        "prices": quotes,
        "routes": routes[:20],
        "best_route": routes[0] if routes else None,
        "total_routes": len(routes),
        "updated": datetime.now().isoformat(),
        "locations": settings.albion_locations,
    }


@router.post("/scan/start")
def scan_start(
    use_full_catalog: bool = Query(True),
    fresh: bool = Query(
        False,
        description="true = очистить кэш и сканировать с нуля; false = продолжить если остановлено",
    ),
):
    result = scan_service.start_scan(use_full_catalog=use_full_catalog, fresh=fresh)
    if result.get("status") == "error":
        raise HTTPException(status_code=500, detail=result.get("detail", "Scan error"))
    return result


@router.post("/scan/stop")
def scan_stop():
    return scan_service.request_stop()


@router.get("/scan-progress")
def scan_progress():
    return scan_service.get_progress()


@router.get("/scan-reset")
@router.post("/scan-reset")
def scan_reset():
    return scan_service.reset_progress()


@router.get("/scan-all-items")
def scan_all_items_compat(
    batch_size: int = Query(200, ge=1, le=5000),
    api_chunk_size: int = Query(40, ge=1, le=100),
    use_full_catalog: bool = Query(True),
):
    """
    Совместимость со старым UI: стартует фоновый скан и возвращает прогресс.
    Параметры batch_size/api_chunk_size игнорируются — скан идёт на сервере целиком.
    """
    _ = (batch_size, api_chunk_size)
    progress = scan_service.get_progress()
    if progress.get("running"):
        return {"status": "running", "progress": progress}
    if progress.get("status") == "completed" and progress.get("processed") >= progress.get("total", 0) > 0:
        return {"status": "completed", "progress": progress, "message": "Сканирование завершено"}

    started = scan_service.start_scan(use_full_catalog=use_full_catalog)
    return {
        "status": "running" if started.get("status") in ("started", "already_running") else started.get("status"),
        "progress": started.get("progress", progress),
    }
