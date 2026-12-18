"""SQLite persistence helpers for the Inventory Reservation Engine."""

from __future__ import annotations

import sqlite3
from datetime import datetime

from .models import InventoryItem, Reservation, ReservationStatus

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS inventory_items (
    sku TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    property_name TEXT NOT NULL,
    total_qty INTEGER NOT NULL CHECK (total_qty >= 0),
    available_qty INTEGER NOT NULL CHECK (available_qty >= 0),
    reserved_qty INTEGER NOT NULL CHECK (reserved_qty >= 0),
    confirmed_qty INTEGER NOT NULL CHECK (confirmed_qty >= 0),
    unit_price_paise INTEGER NOT NULL CHECK (unit_price_paise >= 0),
    version INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL,
    CHECK (available_qty + reserved_qty + confirmed_qty = total_qty)
);

CREATE TABLE IF NOT EXISTS reservations (
    reservation_id TEXT PRIMARY KEY,
    order_id TEXT UNIQUE NOT NULL,
    sku TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    unit_price_paise INTEGER NOT NULL CHECK (unit_price_paise >= 0),
    total_amount_paise INTEGER NOT NULL CHECK (total_amount_paise >= 0),
    status TEXT NOT NULL CHECK (status IN ('PENDING', 'CONFIRMED', 'RELEASED', 'EXPIRED')),
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    release_reason TEXT,
    FOREIGN KEY (sku) REFERENCES inventory_items(sku)
);

CREATE INDEX IF NOT EXISTS idx_reservations_status_expires
    ON reservations(status, expires_at);

CREATE INDEX IF NOT EXISTS idx_reservations_sku
    ON reservations(sku);
"""


def init_connection(db_path: str) -> sqlite3.Connection:
    """Create and initialize a SQLite connection with WAL mode and foreign keys."""
    conn = sqlite3.connect(
        db_path,
        timeout=30.0,
        isolation_level=None,
        check_same_thread=False,
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    if db_path != ":memory:":
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA synchronous = NORMAL;")
    conn.executescript(SCHEMA_SQL)
    return conn


def row_to_item(row: sqlite3.Row) -> InventoryItem:
    return InventoryItem(
        sku=row["sku"],
        name=row["name"],
        property_name=row["property_name"],
        total_qty=row["total_qty"],
        available_qty=row["available_qty"],
        reserved_qty=row["reserved_qty"],
        confirmed_qty=row["confirmed_qty"],
        unit_price_paise=row["unit_price_paise"],
        version=row["version"],
        updated_at=datetime.fromisoformat(row["updated_at"]),
    )


def row_to_reservation(row: sqlite3.Row) -> Reservation:
    return Reservation(
        reservation_id=row["reservation_id"],
        order_id=row["order_id"],
        sku=row["sku"],
        quantity=row["quantity"],
        unit_price_paise=row["unit_price_paise"],
        total_amount_paise=row["total_amount_paise"],
        status=ReservationStatus(row["status"]),
        created_at=datetime.fromisoformat(row["created_at"]),
        expires_at=datetime.fromisoformat(row["expires_at"]),
        updated_at=datetime.fromisoformat(row["updated_at"]),
        release_reason=row["release_reason"],
    )
