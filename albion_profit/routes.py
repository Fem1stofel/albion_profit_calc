"""HTTP API routes."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from albion_profit.albion_client import AlbionApiError, extract_city_quotes, fetch_prices
from albion_profit.catalog import get_item_meta, resolve_item_id, search_catalog
from albion_profit.config import get_settings
from albion_profit.db import db_cursor, get_connection, put_connection
from albion_profit.profit import calculate_profit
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
    Арбитраж из кэша БД:
    покупка = sell-ордер в from (instant buy),
    продажа = buy-ордер в to (instant sell). Fallback: sell→sell.
    """
    if from_location == to_location:
        raise HTTPException(status_code=400, detail="Города должны быть разными")

    try:
        with db_cursor() as cur:
            # Prefer instant: buy at sell orders, sell into buy orders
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
                    'instant' AS mode
                FROM albion.market_orders b
                JOIN albion.market_orders s ON b.item_id = s.item_id
                JOIN albion.items i ON b.item_id = i.item_id
                JOIN albion.locations l1 ON b.location_id = l1.id
                JOIN albion.locations l2 ON s.location_id = l2.id
                WHERE b.location_id = %s
                  AND s.location_id = %s
                  AND b.order_type = 'sell'
                  AND s.order_type = 'buy'
                  AND b.price > 0
                  AND s.price > 0
                  AND b.price < s.price
                ORDER BY (s.price - b.price) DESC
                LIMIT %s
                """,
                (from_location, to_location, max(limit * 5, 500)),
            )
            rows = cur.fetchall()

            if not rows:
                # Fallback: classic sell→sell (list/undercut model)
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

    # Instant routes: buy at sell_price in A, sell at buy_price in B
    routes = []
    for buy_city in quotes:
        if buy_city["sell_price"] <= 0:
            continue
        for sell_city in quotes:
            if buy_city["location_id"] == sell_city["location_id"]:
                continue
            sell_rev = sell_city["buy_price"] if sell_city["buy_price"] > 0 else sell_city["sell_price"]
            if sell_rev <= buy_city["sell_price"]:
                continue
            profit = calculate_profit(buy_city["sell_price"], sell_rev)
            if profit["net_profit"] <= 0:
                continue
            max_qty = min(buy_city["sell_volume"] or 0, sell_city["buy_volume"] or 0) or 1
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
