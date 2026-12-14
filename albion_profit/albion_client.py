"""Albion Online Data Project HTTP client."""

from __future__ import annotations

import time
from collections import defaultdict
from typing import Iterable
from urllib.parse import quote

import requests

from albion_profit.config import API_HEADERS, get_settings


class AlbionApiError(Exception):
    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def chunk_item_ids(
    item_ids: list[str],
    max_ids: int,
    max_url_len: int,
    base_url: str,
    locations: str,
) -> list[list[str]]:
    """Split item ids so URL stays under max length and chunk size."""
    chunks: list[list[str]] = []
    current: list[str] = []
    fixed = f"{base_url}/?locations={locations}&qualities=1"
    fixed_len = len(fixed)

    for item_id in item_ids:
        trial = current + [item_id]
        joined_len = sum(len(quote(x, safe="")) for x in trial) + max(0, len(trial) - 1)
        if current and (len(trial) > max_ids or fixed_len + joined_len > max_url_len):
            chunks.append(current)
            current = [item_id]
        else:
            current.append(item_id)
    if current:
        chunks.append(current)
    return chunks


def _interruptible_sleep(seconds: float, stop_event=None) -> None:
    """Sleep in small steps so stop can interrupt retries quickly."""
    end = time.time() + max(0.0, seconds)
    while time.time() < end:
        if stop_event is not None and stop_event.is_set():
            raise AlbionApiError("Сканирование остановлено", status_code=499)
        time.sleep(min(0.15, end - time.time()))


def fetch_prices(
    item_ids: Iterable[str],
    session: requests.Session | None = None,
    retries: int = 5,
    stop_event=None,
) -> dict[str, list[dict]]:
    """Fetch prices for a list of item ids (one HTTP request). Retries on 429/5xx/timeouts."""
    settings = get_settings()
    ids = list(item_ids)
    if not ids:
        return {}

    own_session = session is None
    session = session or requests.Session()
    joined = ",".join(ids)
    url = f"{settings.albion_api_base}/{joined}"
    params = {"locations": settings.albion_locations, "qualities": "1"}
    last_error: Exception | None = None

    try:
        for attempt in range(retries):
            if stop_event is not None and stop_event.is_set():
                raise AlbionApiError("Сканирование остановлено", status_code=499)
            try:
                response = session.get(
                    url,
                    params=params,
                    headers=API_HEADERS,
                    timeout=20,
                )
            except requests.exceptions.SSLError as e:
                raise AlbionApiError(
                    "SSL ошибка подключения к API Albion (проверьте антивирус/сертификаты)"
                ) from e
            except (
                requests.exceptions.ConnectTimeout,
                requests.exceptions.ReadTimeout,
                requests.exceptions.Timeout,
            ) as e:
                last_error = AlbionApiError(
                    "Таймаут соединения с Albion Data (VPN / сеть / блокировка провайдера)"
                )
                _interruptible_sleep(min(2 ** attempt, 8), stop_event)
                continue
            except requests.exceptions.ConnectionError as e:
                last_error = AlbionApiError(
                    "Не удалось подключиться к Albion Data (возможно, нужен VPN)"
                )
                _interruptible_sleep(min(2 ** attempt, 8), stop_event)
                continue

            if response.status_code == 429 or response.status_code >= 500:
                last_error = AlbionApiError(
                    f"Albion API HTTP {response.status_code} (retry {attempt + 1}/{retries})",
                    status_code=response.status_code,
                )
                retry_after = response.headers.get("Retry-After")
                try:
                    delay = float(retry_after) if retry_after else min(2 ** attempt, 10)
                except ValueError:
                    delay = min(2 ** attempt, 10)
                _interruptible_sleep(delay, stop_event)
                continue

            if response.status_code == 414:
                raise AlbionApiError(
                    "Albion API HTTP 414 — слишком длинный URL (уменьшите SCAN_CHUNK_SIZE)",
                    status_code=414,
                )

            if response.status_code != 200:
                raise AlbionApiError(
                    f"Albion API HTTP {response.status_code} ({response.reason or 'error'})",
                    status_code=response.status_code,
                )

            grouped: dict[str, list[dict]] = defaultdict(list)
            for row in response.json():
                item_id = row.get("item_id")
                if item_id:
                    grouped[item_id].append(row)
            return grouped

        if last_error:
            raise last_error
        raise AlbionApiError("Albion API: исчерпаны попытки запроса")
    finally:
        if own_session:
            session.close()


def fetch_history_averages(
    item_ids: Iterable[str],
    locations: Iterable[str],
    *,
    time_scale: int = 24,
    session: requests.Session | None = None,
) -> dict[tuple[str, str], int]:
    """
    Latest non-zero avg_price from charts history.

    Albion current prices are only what players uploaded recently. History still
    has market activity for cities that currently show sell_min=0.
    Returns {(item_id, city_name): avg_price}.
    """
    settings = get_settings()
    ids = [i for i in item_ids if i]
    cities = [c for c in locations if c]
    if not ids or not cities:
        return {}

    own_session = session is None
    session = session or requests.Session()
    out: dict[tuple[str, str], int] = {}
    # History URLs grow fast; keep chunks small.
    chunk_size = 20
    try:
        for i in range(0, len(ids), chunk_size):
            chunk = ids[i : i + chunk_size]
            joined = ",".join(chunk)
            url = f"{settings.albion_history_base}/{joined}"
            try:
                response = session.get(
                    url,
                    params={
                        "locations": ",".join(cities),
                        "time-scale": time_scale,
                        "qualities": 1,
                    },
                    headers=API_HEADERS,
                    timeout=25,
                )
            except requests.RequestException:
                continue
            if response.status_code != 200:
                continue
            payload = response.json()
            if not isinstance(payload, list):
                continue
            for block in payload:
                item_id = block.get("item_id")
                city = block.get("location")
                points = block.get("data") or []
                if not item_id or not city or not points:
                    continue
                avg = 0
                for point in reversed(points):
                    price = int(point.get("avg_price") or 0)
                    if price > 0:
                        avg = price
                        break
                if avg > 0:
                    out[(item_id, city)] = avg
    finally:
        if own_session:
            session.close()
    return out


def extract_city_quotes(price_rows: list[dict]) -> list[dict]:
    """
    Normalize API rows into city quotes.

    sell_price_min → sell quote (купил сразу / ориентир выставления)
    buy_price_max  → buy quote (хранится, в расчётах листинга не используется)
    """
    settings = get_settings()
    quotes = []
    for price_data in price_rows:
        city = price_data.get("city")
        if not city or city not in settings.city_map:
            continue
        sell_min = int(price_data.get("sell_price_min", 0) or 0)
        buy_max = int(price_data.get("buy_price_max", 0) or 0)
        if buy_max <= 0:
            buy_max = int(price_data.get("buy_price_min", 0) or 0)
        quotes.append(
            {
                "city": city,
                "location_id": settings.city_map[city],
                "sell_price": sell_min,
                "buy_price": buy_max,
                "sell_volume": int(price_data.get("sell_volume", 0) or 0),
                "buy_volume": int(price_data.get("buy_volume", 0) or 0),
            }
        )
    return quotes
