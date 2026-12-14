"""PostgreSQL connection pool helpers."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator, Optional

from psycopg2.pool import ThreadedConnectionPool

from albion_profit.config import get_settings

_pool: Optional[ThreadedConnectionPool] = None


def init_pool() -> None:
    global _pool
    if _pool is not None:
        return
    settings = get_settings()
    _pool = ThreadedConnectionPool(
        settings.db_pool_min,
        settings.db_pool_max,
        **settings.db_dsn_kwargs,
    )


def close_pool() -> None:
    global _pool
    if _pool is not None:
        _pool.closeall()
        _pool = None


def get_connection():
    """Checkout a connection from the pool (caller must put_connection)."""
    if _pool is None:
        init_pool()
    assert _pool is not None
    conn = _pool.getconn()
    with conn.cursor() as cur:
        cur.execute("SET search_path TO albion, public")
    return conn


def put_connection(conn) -> None:
    if _pool is None:
        try:
            conn.close()
        except Exception:
            pass
        return
    _pool.putconn(conn)


@contextmanager
def db_cursor(commit: bool = False) -> Iterator:
    conn = get_connection()
    cur = conn.cursor()
    try:
        yield cur
        if commit:
            conn.commit()
        else:
            conn.rollback()
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        put_connection(conn)
