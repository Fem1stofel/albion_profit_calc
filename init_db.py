"""
Albion Profit Calculator - Database Initialization / Upgrade
===========================================================
1. Создаёт БД albion_profit при необходимости
2. Применяет idempotent init.sql
3. Прогоняет SQL из migrations/*.sql (через schema_migrations)
4. Сидит каталог предметов из data/items.json.gz
"""

from __future__ import annotations

import gzip
import json
import os
import re
import sys
from pathlib import Path

from dotenv import load_dotenv
import psycopg2
from psycopg2 import sql
from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT
from psycopg2.extras import execute_values

load_dotenv()

DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = int(os.getenv("DB_PORT", 5432))
DB_USER = os.getenv("DB_USER", "postgres")
DB_PASSWORD = os.getenv("DB_PASSWORD", "123")
DB_NAME = os.getenv("DB_NAME", "albion_profit")
DB_SCHEMA = os.getenv("DB_SCHEMA", "albion")

BASE_DIR = Path(__file__).resolve().parent
INIT_SQL_FILE = BASE_DIR / "init.sql"
MIGRATIONS_DIR = BASE_DIR / "migrations"
COMPRESSED_ITEMS_FILE = BASE_DIR / "data" / "items.json.gz"

TIER_RE = re.compile(r"^T(\d+)_")
ENCHANT_RE = re.compile(r"@(\d+)$")


def get_maintenance_connection():
    for db_candidate in ["postgres", "template1"]:
        try:
            conn = psycopg2.connect(
                host=DB_HOST,
                port=DB_PORT,
                user=DB_USER,
                password=DB_PASSWORD,
                database=db_candidate,
                connect_timeout=5,
            )
            conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
            return conn
        except Exception:
            continue
    raise psycopg2.OperationalError(
        f"Не удалось подключиться к системной базе на {DB_HOST}:{DB_PORT}"
    )


def get_target_connection():
    return psycopg2.connect(
        host=DB_HOST,
        port=DB_PORT,
        user=DB_USER,
        password=DB_PASSWORD,
        database=DB_NAME,
        connect_timeout=5,
    )


def database_exists() -> bool:
    conn = get_maintenance_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (DB_NAME,))
        exists = cur.fetchone() is not None
        cur.close()
        return exists
    finally:
        conn.close()


def create_database():
    conn = get_maintenance_connection()
    try:
        cur = conn.cursor()
        print(f"[*] База '{DB_NAME}' не найдена. Создаю...")
        cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(DB_NAME)))
        cur.close()
        print(f"[OK] База '{DB_NAME}' создана.")
    finally:
        conn.close()


def apply_init_sql():
    if not INIT_SQL_FILE.exists():
        print(f"[!] init.sql не найден: {INIT_SQL_FILE}")
        return

    conn = get_target_connection()
    try:
        cur = conn.cursor()
        sql_content = INIT_SQL_FILE.read_text(encoding="utf-8")
        cur.execute(sql_content)
        conn.commit()
        cur.close()
        print(f"[OK] init.sql применён (схема {DB_SCHEMA}).")
    finally:
        conn.close()


def _parse_item_meta(item_id: str, payload) -> tuple:
    if isinstance(payload, dict):
        ru = payload.get("ru") or item_id
        en = payload.get("en") or item_id
        category = payload.get("category")
    elif isinstance(payload, list):
        ru = payload[0] if payload else item_id
        en = payload[1] if len(payload) > 1 else item_id
        category = None
    else:
        ru = payload if payload else item_id
        en = item_id
        category = None

    tier_match = TIER_RE.match(item_id)
    tier = int(tier_match.group(1)) if tier_match else 0
    ench_match = ENCHANT_RE.search(item_id)
    enchantment = int(ench_match.group(1)) if ench_match else 0
    return (item_id, ru, en, category, tier, enchantment, 1.0, 1)


def apply_migrations():
    if not MIGRATIONS_DIR.exists():
        print("[*] Папка migrations/ отсутствует — пропускаю.")
        return

    files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    if not files:
        print("[*] Нет SQL-миграций.")
        return

    conn = get_target_connection()
    try:
        cur = conn.cursor()
        cur.execute("SET search_path TO albion, public")
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS albion.schema_migrations (
                version VARCHAR(64) PRIMARY KEY,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                note TEXT DEFAULT ''
            )
            """
        )
        conn.commit()

        for path in files:
            version = path.stem
            cur.execute(
                "SELECT 1 FROM albion.schema_migrations WHERE version = %s",
                (version,),
            )
            if cur.fetchone():
                print(f"[=] Миграция уже применена: {version}")
                continue

            print(f"[*] Миграция: {version}")
            cur.execute(path.read_text(encoding="utf-8"))
            cur.execute(
                """
                INSERT INTO albion.schema_migrations (version, note)
                VALUES (%s, %s)
                ON CONFLICT (version) DO NOTHING
                """,
                (version, f"Applied from {path.name}"),
            )
            conn.commit()
            print(f"[OK] Миграция {version} применена.")
        cur.close()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def seed_items_if_needed(force: bool = False):
    if not COMPRESSED_ITEMS_FILE.exists():
        print(f"[!] Нет каталога: {COMPRESSED_ITEMS_FILE}")
        return

    conn = get_target_connection()
    try:
        cur = conn.cursor()
        cur.execute(f"SET search_path TO {DB_SCHEMA}, public")
        cur.execute("SELECT COUNT(*) FROM albion.items")
        count = cur.fetchone()[0]
        cur.execute(
            "SELECT 1 FROM albion.schema_migrations WHERE version = %s",
            ("seed_items_v2",),
        )
        seeded = cur.fetchone() is not None

        if not force and count > 0 and seeded:
            print(f"[OK] items уже наполнены ({count} записей, seed_items_v2).")
            cur.close()
            return

        print(f"[*] Импорт каталога из {COMPRESSED_ITEMS_FILE.name}...")
        with gzip.open(COMPRESSED_ITEMS_FILE, "rt", encoding="utf-8") as f:
            items_data = json.load(f)

        records = [_parse_item_meta(k, v) for k, v in items_data.items()]
        execute_values(
            cur,
            """
            INSERT INTO albion.items (
                item_id, name, name_en, category, tier, enchantment, weight, stack_size, updated_at
            )
            VALUES %s
            ON CONFLICT (item_id) DO UPDATE SET
                name = EXCLUDED.name,
                name_en = COALESCE(EXCLUDED.name_en, albion.items.name_en),
                category = COALESCE(EXCLUDED.category, albion.items.category),
                tier = EXCLUDED.tier,
                enchantment = EXCLUDED.enchantment,
                updated_at = NOW()
            """,
            records,
            template="(%s, %s, %s, %s, %s, %s, %s, %s, NOW())",
            page_size=2000,
        )
        cur.execute(
            """
            INSERT INTO albion.schema_migrations (version, note)
            VALUES ('seed_items_v2', 'Catalog import from items.json.gz with name_en/tier/enchant')
            ON CONFLICT (version) DO NOTHING
            """
        )
        conn.commit()
        print(f"[OK] Импортировано/обновлено {len(records)} предметов.")
        cur.close()
    finally:
        conn.close()


def verify_database():
    conn = get_target_connection()
    try:
        cur = conn.cursor()
        cur.execute(f"SET search_path TO {DB_SCHEMA}, public")
        cur.execute("SELECT * FROM albion.v_market_stats")
        cols = [d[0] for d in cur.description]
        row = cur.fetchone()
        stats = dict(zip(cols, row))

        cur.execute("SELECT version, applied_at FROM albion.schema_migrations ORDER BY version")
        migrations = cur.fetchall()

        cur.execute(
            """
            SELECT COUNT(*) FROM information_schema.tables
            WHERE table_schema = 'albion' AND table_name = 'scan_jobs'
            """
        )
        has_scan = cur.fetchone()[0] == 1
        cur.close()
    finally:
        conn.close()

    print("=" * 60)
    print(f"[OK] БД '{DB_NAME}' готова @ {DB_HOST}:{DB_PORT}")
    for k, v in stats.items():
        print(f"     {k}: {v}")
    print(f"     scan_jobs table: {'yes' if has_scan else 'NO'}")
    print("     migrations:")
    for version, applied_at in migrations:
        print(f"       - {version} @ {applied_at}")
    print("=" * 60)


def init_database(auto_create: bool = True, force_seed: bool = False):
    print("=" * 60)
    print("[*] Инициализация / апгрейд PostgreSQL")
    print(f"    {DB_USER}@{DB_HOST}:{DB_PORT}/{DB_NAME}")
    print("=" * 60)

    if database_exists():
        print(f"[OK] База '{DB_NAME}' найдена.")
    else:
        if not auto_create:
            raise RuntimeError(f"База '{DB_NAME}' не существует.")
        create_database()

    apply_init_sql()
    apply_migrations()
    seed_items_if_needed(force=force_seed)
    verify_database()


if __name__ == "__main__":
    force = "--force-seed" in sys.argv
    try:
        init_database(auto_create=True, force_seed=force)
        sys.exit(0)
    except Exception as exc:
        print(f"\n[!] КРИТИЧЕСКАЯ ОШИБКА инициализации БД: {exc}")
        sys.exit(1)
