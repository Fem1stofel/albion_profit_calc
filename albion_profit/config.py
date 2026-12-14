"""Application settings loaded from environment / .env."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    app_host: str = os.getenv("APP_HOST", "0.0.0.0")
    app_port: int = int(os.getenv("APP_PORT", "8000"))

    db_host: str = os.getenv("DB_HOST", "localhost")
    db_port: int = int(os.getenv("DB_PORT", "5432"))
    db_name: str = os.getenv("DB_NAME", "albion_profit")
    db_user: str = os.getenv("DB_USER", "postgres")
    db_password: str = os.getenv("DB_PASSWORD", "123")
    db_schema: str = os.getenv("DB_SCHEMA", "albion")
    db_pool_min: int = int(os.getenv("DB_POOL_MIN", "1"))
    db_pool_max: int = int(os.getenv("DB_POOL_MAX", "8"))

    albion_api_base: str = os.getenv(
        "ALBION_API_BASE",
        "https://www.albion-online-data.com/api/v2/stats/prices",
    )
    albion_history_base: str = os.getenv(
        "ALBION_HISTORY_BASE",
        "https://www.albion-online-data.com/api/v2/stats/history",
    )
    albion_items_data_url: str = os.getenv(
        "ALBION_ITEMS_DATA_URL",
        "https://raw.githubusercontent.com/ao-data/ao-bin-dumps/master/formatted/items.json",
    )
    compressed_items_file: Path = field(
        default_factory=lambda: BASE_DIR / "data" / "items.json.gz"
    )

    # Scan tuning — stay under ~180 req/min and ~300 req/5min
    scan_chunk_size: int = int(os.getenv("SCAN_CHUNK_SIZE", "50"))
    scan_workers: int = int(os.getenv("SCAN_WORKERS", "2"))
    scan_request_delay: float = float(os.getenv("SCAN_REQUEST_DELAY", "0.55"))
    scan_max_url_len: int = int(os.getenv("SCAN_MAX_URL_LEN", "3500"))

    locations: tuple[str, ...] = (
        "Thetford",
        "Fort Sterling",
        "Martlock",
        "Bridgewatch",
        "Lymhurst",
        "Caerleon",
        "Black Market",
    )
    city_map: dict[str, int] = field(
        default_factory=lambda: {
            "Thetford": 4,
            "Fort Sterling": 5,
            "Martlock": 6,
            "Bridgewatch": 7,
            "Lymhurst": 8,
            "Caerleon": 9,
            "Black Market": 10,
        }
    )

    @property
    def albion_locations(self) -> str:
        return ",".join(self.locations)

    @property
    def db_dsn_kwargs(self) -> dict:
        return {
            "host": self.db_host,
            "port": self.db_port,
            "database": self.db_name,
            "user": self.db_user,
            "password": self.db_password,
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


API_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Encoding": "gzip, deflate",
    "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
}
