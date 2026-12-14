"""Background market scanner with rate-limited parallel fetches."""

from __future__ import annotations

import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any

from psycopg2.extras import execute_values

from albion_profit.albion_client import AlbionApiError, chunk_item_ids, fetch_prices
from albion_profit.catalog import get_item_meta, load_items_catalog
from albion_profit.config import get_settings
from albion_profit.db import get_connection, put_connection
from albion_profit.materials import list_resource_material_ids, prioritize_materials

_lock = threading.Lock()
_stop_event = threading.Event()
_worker: threading.Thread | None = None
_job_id: int | None = None
_last_db_sync = 0.0
_scan_items: list[str] = []
_executor: ThreadPoolExecutor | None = None

TIER_RE = re.compile(r"^T(\d+)_")
ENCHANT_RE = re.compile(r"@(\d+)$")

_progress: dict[str, Any] = {
    "running": False,
    "started": False,
    "status": "idle",
    "job_id": None,
    "total": 0,
    "processed": 0,
    "current_item": "",
    "errors": 0,
    "found_routes": 0,
    "last_error": "",
    "eta_seconds": None,
    "started_at": None,
    "finished_at": None,
    "can_resume": False,
}


def get_progress(public: bool = True) -> dict:
    with _lock:
        data = deepcopy(_progress)
        data["can_resume"] = (
            (not data.get("running"))
            and data.get("status") == "stopped"
            and int(data.get("processed") or 0) < int(data.get("total") or 0)
            and bool(_scan_items)
        )
    if public:
        data.pop("all_items", None)
    return data


def _set_progress(**kwargs) -> None:
    with _lock:
        _progress.update(kwargs)


def _inc_progress(**kwargs) -> None:
    with _lock:
        for key, value in kwargs.items():
            _progress[key] = _progress.get(key, 0) + value


def is_running() -> bool:
    with _lock:
        return bool(_progress.get("running"))


def _worker_alive() -> bool:
    return bool(_worker and _worker.is_alive())


def _ts_to_dt(value):
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, tz=timezone.utc)
    return value


def _create_scan_job(total: int, processed: int = 0) -> int | None:
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO albion.scan_jobs (
                status, total, processed, errors, found_routes,
                current_item, last_error, started_at, updated_at
            )
            VALUES ('starting', %s, %s, 0, 0, '', '', NOW(), NOW())
            RETURNING id
            """,
            (total, processed),
        )
        job_id = cur.fetchone()[0]
        conn.commit()
        cur.close()
        return job_id
    except Exception as e:
        conn.rollback()
        print(f"[!] Не удалось создать scan_job: {e}")
        return None
    finally:
        put_connection(conn)


def _sync_job_to_db(force: bool = False) -> None:
    global _last_db_sync, _job_id
    now = time.time()
    if not force and (now - _last_db_sync) < 1.0:
        return
    if _job_id is None:
        return

    with _lock:
        snapshot = deepcopy(_progress)

    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            UPDATE albion.scan_jobs SET
                status = %s,
                total = %s,
                processed = %s,
                errors = %s,
                found_routes = %s,
                current_item = %s,
                last_error = %s,
                eta_seconds = %s,
                started_at = COALESCE(%s, started_at),
                finished_at = %s,
                updated_at = NOW()
            WHERE id = %s
            """,
            (
                snapshot.get("status") or "idle",
                int(snapshot.get("total") or 0),
                int(snapshot.get("processed") or 0),
                int(snapshot.get("errors") or 0),
                int(snapshot.get("found_routes") or 0),
                snapshot.get("current_item") or "",
                snapshot.get("last_error") or "",
                snapshot.get("eta_seconds"),
                _ts_to_dt(snapshot.get("started_at")),
                _ts_to_dt(snapshot.get("finished_at")),
                _job_id,
            ),
        )
        conn.commit()
        cur.close()
        _last_db_sync = now
    except Exception as e:
        conn.rollback()
        print(f"[!] sync scan_job failed: {e}")
    finally:
        put_connection(conn)


def restore_progress_from_db() -> dict | None:
    global _job_id
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT id, status, total, processed, errors, found_routes,
                   current_item, last_error, eta_seconds, started_at, finished_at
            FROM albion.scan_jobs
            ORDER BY id DESC
            LIMIT 1
            """
        )
        row = cur.fetchone()
        cur.close()
        if not row:
            return None
        (
            job_id,
            status,
            total,
            processed,
            errors,
            found_routes,
            current_item,
            last_error,
            eta_seconds,
            started_at,
            finished_at,
        ) = row
        # After process restart any 'running' job is stale
        if status in ("running", "starting", "stopping"):
            status = "stopped"
            last_error = last_error or "Прервано перезапуском сервера"
        with _lock:
            _progress.update(
                {
                    "running": False,
                    "started": True,
                    "status": status if status in ("completed", "stopped", "idle") else "stopped",
                    "job_id": job_id,
                    "total": total or 0,
                    "processed": processed or 0,
                    "errors": errors or 0,
                    "found_routes": found_routes or 0,
                    "current_item": current_item or "",
                    "last_error": last_error or "",
                    "eta_seconds": eta_seconds,
                    "started_at": started_at.timestamp() if started_at else None,
                    "finished_at": finished_at.timestamp() if finished_at else None,
                }
            )
            _job_id = job_id
        return get_progress()
    except Exception:
        return None
    finally:
        put_connection(conn)


def _shutdown_executor() -> None:
    global _executor
    if _executor is not None:
        try:
            _executor.shutdown(wait=False, cancel_futures=True)
        except TypeError:
            _executor.shutdown(wait=False)
        except Exception:
            pass
        _executor = None


def request_stop() -> dict:
    """Ask the worker to stop ASAP (cancels pending futures)."""
    _stop_event.set()
    _shutdown_executor()
    with _lock:
        if _progress.get("running") or _progress.get("status") in ("running", "starting"):
            _progress["status"] = "stopping"
            _progress["last_error"] = "Остановлено пользователем"
    _sync_job_to_db(force=True)

    # If worker already dead, finalize immediately
    if not _worker_alive():
        with _lock:
            processed = int(_progress.get("processed") or 0)
            total = int(_progress.get("total") or 0)
            _progress["running"] = False
            _progress["status"] = "stopped" if processed < total else "completed"
            _progress["finished_at"] = time.time()
            _progress["current_item"] = ""
        _sync_job_to_db(force=True)

    return {"status": "stopping", "progress": get_progress()}


def reset_progress() -> dict:
    global _worker, _job_id, _scan_items
    _stop_event.set()
    _shutdown_executor()
    if _worker and _worker.is_alive() and threading.current_thread() is not _worker:
        _worker.join(timeout=2.0)
    with _lock:
        _progress.clear()
        _progress.update(
            {
                "running": False,
                "started": False,
                "status": "idle",
                "job_id": None,
                "total": 0,
                "processed": 0,
                "current_item": "",
                "errors": 0,
                "found_routes": 0,
                "last_error": "",
                "eta_seconds": None,
                "started_at": None,
                "finished_at": None,
                "can_resume": False,
            }
        )
    _worker = None
    _job_id = None
    _scan_items = []
    return {"status": "reset", "progress": get_progress()}


def clear_market_cache() -> int:
    """Wipe cached market orders so a fresh scan never mixes with stale prices/routes."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM albion.market_orders")
        before = cur.fetchone()[0]
        cur.execute("TRUNCATE TABLE albion.market_orders RESTART IDENTITY")
        cur.execute(
            """
            SELECT EXISTS (
                SELECT 1 FROM information_schema.tables
                WHERE table_schema = 'albion' AND table_name = 'price_history'
            )
            """
        )
        if cur.fetchone()[0]:
            cur.execute("TRUNCATE TABLE albion.price_history RESTART IDENTITY")
        conn.commit()
        cur.close()
        print(f"[*] Кэш рынка очищен: удалено {before} ордеров.")
        return before
    except Exception:
        conn.rollback()
        raise
    finally:
        put_connection(conn)


def _item_row(item_id: str) -> tuple:
    meta = get_item_meta(item_id)
    tier_m = TIER_RE.match(item_id)
    ench_m = ENCHANT_RE.search(item_id)
    return (
        item_id,
        meta.get("name_ru") or item_id,
        meta.get("name_en") or item_id,
        int(tier_m.group(1)) if tier_m else 0,
        int(ench_m.group(1)) if ench_m else 0,
        1.0,
    )


def _persist_chunk(item_ids: list[str], grouped: dict[str, list[dict]]) -> int:
    """
    Write every non-zero buy/sell quote from the API into market_orders.

    No transport-profit filter: a resource with a price in only one city
    (or with lossy routes) is still stored for craft / refine.
    Returns how many items got sell quotes in 2+ cities (progress metric only).
    """
    settings = get_settings()
    item_rows = []
    order_rows = []
    multi_city = 0

    for item_id in item_ids:
        item_rows.append(_item_row(item_id))
        cities_with_sell = 0
        for row in grouped.get(item_id, []):
            city = row.get("city")
            if city not in settings.city_map:
                continue
            location_id = settings.city_map[city]
            sell_min = int(row.get("sell_price_min", 0) or 0)
            buy_max = int(row.get("buy_price_max", 0) or 0)
            if buy_max <= 0:
                buy_max = int(row.get("buy_price_min", 0) or 0)
            sell_vol = int(row.get("sell_volume", 0) or 0)
            buy_vol = int(row.get("buy_volume", 0) or 0)

            # Persist any live quote — profit between cities is irrelevant here.
            if sell_min > 0:
                order_rows.append((item_id, location_id, "sell", sell_min, sell_vol))
                cities_with_sell += 1
            if buy_max > 0:
                order_rows.append((item_id, location_id, "buy", buy_max, buy_vol))
        if cities_with_sell >= 2:
            multi_city += 1

    conn = get_connection()
    try:
        cur = conn.cursor()
        if item_rows:
            execute_values(
                cur,
                """
                INSERT INTO albion.items (item_id, name, name_en, tier, enchantment, weight, updated_at)
                VALUES %s
                ON CONFLICT (item_id) DO UPDATE SET
                    name = EXCLUDED.name,
                    name_en = COALESCE(EXCLUDED.name_en, albion.items.name_en),
                    tier = EXCLUDED.tier,
                    enchantment = EXCLUDED.enchantment,
                    updated_at = NOW()
                """,
                item_rows,
                template="(%s, %s, %s, %s, %s, %s, NOW())",
                page_size=500,
            )
        if order_rows:
            execute_values(
                cur,
                """
                INSERT INTO albion.market_orders (item_id, location_id, order_type, price, quantity, observed_at)
                VALUES %s
                ON CONFLICT (item_id, location_id, order_type)
                DO UPDATE SET price = EXCLUDED.price, quantity = EXCLUDED.quantity, observed_at = NOW()
                """,
                order_rows,
                template="(%s, %s, %s, %s, %s, NOW())",
                page_size=1000,
            )
        conn.commit()
        cur.close()
    except Exception:
        conn.rollback()
        raise
    finally:
        put_connection(conn)

    return multi_city


def _fetch_and_persist_ids(item_ids: list[str], stop_event: threading.Event | None = None) -> int:
    """Fetch prices for ids in scan-sized chunks and persist all quotes."""
    if not item_ids:
        return 0
    settings = get_settings()
    stop = stop_event or _stop_event
    chunks = chunk_item_ids(
        item_ids,
        max_ids=settings.scan_chunk_size,
        max_url_len=settings.scan_max_url_len,
        base_url=settings.albion_api_base,
        locations=settings.albion_locations,
    )
    multi_city = 0
    for chunk in chunks:
        if stop.is_set():
            break
        grouped = fetch_prices(chunk, None, 5, stop)
        multi_city += _persist_chunk(chunk, grouped)
        delayed = 0.0
        while delayed < settings.scan_request_delay and not stop.is_set():
            step = min(0.1, settings.scan_request_delay - delayed)
            time.sleep(step)
            delayed += step
    return multi_city


def _refresh_all_materials() -> int:
    """
    Dedicated pass: every raw resource + refined material, regardless of
    transport profit. Ensures craft prices are present even if the main
    catalog scan was stopped early or a chunk failed.
    """
    materials = list_resource_material_ids()
    if not materials:
        return 0
    _set_progress(current_item=f"materials:{materials[0]}")
    return _fetch_and_persist_ids(materials)


def _scan_worker(item_ids: list[str], start_index: int = 0) -> None:
    global _job_id, _executor
    settings = get_settings()
    remaining_ids = item_ids[start_index:]
    chunks = chunk_item_ids(
        remaining_ids,
        max_ids=settings.scan_chunk_size,
        max_url_len=settings.scan_max_url_len,
        base_url=settings.albion_api_base,
        locations=settings.albion_locations,
    )
    total = len(item_ids)
    processed = start_index
    started_at = time.time()

    if _job_id is None:
        _job_id = _create_scan_job(total, processed)

    _set_progress(
        running=True,
        started=True,
        status="running",
        job_id=_job_id,
        total=total,
        processed=processed,
        last_error="",
        started_at=get_progress().get("started_at") or started_at,
        finished_at=None,
        eta_seconds=None,
        current_item=chunks[0][0] if chunks else "",
    )
    _sync_job_to_db(force=True)

    # Fresh start: pull all resources/materials first so craft never depends on
    # finishing the full 12k catalog or on transport-route profit.
    if start_index == 0 and not _stop_event.is_set():
        try:
            found = _refresh_all_materials()
            _inc_progress(found_routes=found)
            _sync_job_to_db()
        except AlbionApiError as e:
            if "остановл" not in e.message.lower() and "stopped" not in e.message.lower():
                _set_progress(last_error=f"Материалы (старт): {e.message}")
        except Exception as e:
            _set_progress(last_error=f"Материалы (старт): {e}")

    _executor = ThreadPoolExecutor(max_workers=settings.scan_workers)
    try:
        idx = 0
        while idx < len(chunks) and not _stop_event.is_set():
            batch = chunks[idx : idx + settings.scan_workers]
            idx += len(batch)

            futures = {}
            for chunk in batch:
                if _stop_event.is_set():
                    break
                futures[
                    _executor.submit(fetch_prices, chunk, None, 5, _stop_event)
                ] = chunk
                # cooperative delay
                delayed = 0.0
                while delayed < settings.scan_request_delay and not _stop_event.is_set():
                    step = min(0.1, settings.scan_request_delay - delayed)
                    time.sleep(step)
                    delayed += step

            for fut in as_completed(futures):
                chunk = futures[fut]
                if _stop_event.is_set():
                    for pending in futures:
                        pending.cancel()
                    break

                _set_progress(current_item=chunk[0])
                try:
                    if fut.cancelled():
                        continue
                    grouped = fut.result()
                    try:
                        found = _persist_chunk(chunk, grouped)
                    except Exception:
                        time.sleep(0.3)
                        found = _persist_chunk(chunk, grouped)
                    _inc_progress(found_routes=found)
                except AlbionApiError as e:
                    if "остановл" in e.message.lower() or "stopped" in e.message.lower():
                        break
                    _inc_progress(errors=len(chunk))
                    _set_progress(last_error=e.message)
                except Exception as e:
                    _inc_progress(errors=len(chunk))
                    _set_progress(last_error=f"Ошибка записи в БД: {e}")

                processed += len(chunk)
                elapsed = max(time.time() - started_at, 0.001)
                done_this_run = max(processed - start_index, 1)
                rate = done_this_run / elapsed
                remaining = max(total - processed, 0)
                eta = int(remaining / rate) if rate > 0 else None
                _set_progress(processed=processed, eta_seconds=eta)
                _sync_job_to_db()
    finally:
        _shutdown_executor()
        stopped = _stop_event.is_set()
        # End pass: refresh materials again so late price updates land in DB
        # even when those items never had a profitable city→city route.
        if not stopped:
            try:
                found = _refresh_all_materials()
                _inc_progress(found_routes=found)
            except Exception as e:
                _set_progress(last_error=f"Материалы (финиш): {e}")
        _set_progress(
            running=False,
            status="stopped" if stopped and processed < total else "completed",
            finished_at=time.time(),
            current_item="",
            processed=processed,
        )
        _sync_job_to_db(force=True)


def start_scan(use_full_catalog: bool = True, fresh: bool = False) -> dict:
    """
    Start or resume scanning.
    fresh=True  -> wipe market cache and scan from 0
    fresh=False -> resume from last processed if possible
    """
    global _worker, _scan_items, _job_id

    # Stale running flag after crashed worker
    if is_running() and not _worker_alive():
        _set_progress(running=False, status="stopped", last_error="Скан был прерван, можно продолжить")
        _sync_job_to_db(force=True)

    if is_running() and _worker_alive():
        return {"status": "already_running", "progress": get_progress()}

    progress = get_progress()
    processed_now = int(progress.get("processed") or 0)
    total_now = int(progress.get("total") or 0)
    can_resume = (
        not fresh
        and progress.get("status") == "stopped"
        and processed_now > 0
        and processed_now < total_now
    )

    if can_resume:
        item_ids = list(_scan_items) if _scan_items else prioritize_materials(
            list(load_items_catalog().keys())
        )
        _scan_items = list(item_ids)
        start_index = min(processed_now, len(item_ids))
        cleared = 0
        mode = "resume"
    else:
        if use_full_catalog:
            item_ids = prioritize_materials(list(load_items_catalog().keys()))
        else:
            item_ids = []
            try:
                conn = get_connection()
                try:
                    cur = conn.cursor()
                    cur.execute("SELECT DISTINCT item_id FROM albion.market_orders")
                    item_ids = [r[0] for r in cur.fetchall()]
                    cur.close()
                finally:
                    put_connection(conn)
            except Exception:
                pass
            if not item_ids:
                item_ids = list(load_items_catalog().keys())
            item_ids = prioritize_materials(item_ids)

        if not item_ids:
            return {"status": "error", "detail": "Список предметов пуст", "progress": get_progress()}

        if _worker and _worker.is_alive():
            _stop_event.set()
            _shutdown_executor()
            _worker.join(timeout=2.0)

        try:
            cleared = clear_market_cache()
        except Exception as e:
            return {
                "status": "error",
                "detail": f"Не удалось очистить старые ордера перед сканом: {e}",
                "progress": get_progress(),
            }

        _scan_items = list(item_ids)
        start_index = 0
        _job_id = None
        mode = "fresh"

    _stop_event.clear()
    with _lock:
        _progress.update(
            {
                "running": True,
                "started": True,
                "status": "starting",
                "total": len(item_ids),
                "processed": start_index,
                "current_item": "",
                "errors": 0 if mode == "fresh" else int(_progress.get("errors") or 0),
                "found_routes": 0 if mode == "fresh" else int(_progress.get("found_routes") or 0),
                "last_error": "",
                "eta_seconds": None,
                "started_at": time.time() if mode == "fresh" else (_progress.get("started_at") or time.time()),
                "finished_at": None,
                "cleared_orders": cleared,
                "mode": mode,
            }
        )

    _worker = threading.Thread(
        target=_scan_worker,
        args=(item_ids, start_index),
        daemon=True,
        name="albion-scan",
    )
    _worker.start()
    return {
        "status": "started",
        "mode": mode,
        "cleared_orders": cleared,
        "resumed_from": start_index,
        "progress": get_progress(),
    }
