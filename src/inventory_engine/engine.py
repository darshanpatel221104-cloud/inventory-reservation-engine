"""Core concurrency-safe Inventory Reservation Engine."""

from __future__ import annotations

import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Iterator

from .exceptions import (
    ConcurrencyConflictError,
    InsufficientStockError,
    InvalidReservationStateError,
    ItemNotFoundError,
    ReservationNotFoundError,
    ValidationError,
)
from .locale_in import (
    format_date_in,
    format_datetime_in,
    format_indian_number,
    format_inr,
    now_ist,
    to_ist,
)
from .models import ExpiryRunResult, InventoryItem, Reservation, ReservationStatus
from .storage import init_connection, row_to_item, row_to_reservation


class InventoryReservationEngine:
    """Thread-safe, transaction-backed inventory reservation engine."""

    def __init__(self, db_path: str = ":memory:") -> None:
        self._db_path = db_path
        self._lock = threading.RLock()
        self._conn = init_connection(db_path)

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        with self._lock:
            self._conn.close()

    def __enter__(self) -> InventoryReservationEngine:
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        """Acquire lock and execute within an atomic BEGIN IMMEDIATE transaction."""
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE;")
            try:
                yield self._conn
                self._conn.execute("COMMIT;")
            except BaseException:
                if self._conn.in_transaction:
                    self._conn.execute("ROLLBACK;")
                raise

    def register_item(
        self,
        sku: str,
        name: str,
        property_name: str,
        total_qty: int,
        unit_price_paise: int,
        now: datetime | None = None,
    ) -> InventoryItem:
        """Register a new bookable hospitality SKU."""
        if not sku or not sku.strip():
            raise ValidationError("sku must be a non-empty string")
        if not name or not name.strip():
            raise ValidationError("name must be a non-empty string")
        if not property_name or not property_name.strip():
            raise ValidationError("property_name must be a non-empty string")
        if isinstance(total_qty, bool) or total_qty < 0:
            raise ValidationError("total_qty must be a non-negative integer")
        if isinstance(unit_price_paise, bool) or unit_price_paise < 0:
            raise ValidationError("unit_price_paise must be a non-negative integer")

        ts = to_ist(now) if now is not None else now_ist()
        ts_iso = ts.isoformat()

        with self._transaction() as conn:
            try:
                conn.execute(
                    """
                    INSERT INTO inventory_items (
                        sku, name, property_name,
                        total_qty, available_qty, reserved_qty, confirmed_qty,
                        unit_price_paise, version, updated_at
                    ) VALUES (?, ?, ?, ?, ?, 0, 0, ?, 1, ?)
                    """,
                    (
                        sku.strip(),
                        name.strip(),
                        property_name.strip(),
                        total_qty,
                        total_qty,
                        unit_price_paise,
                        ts_iso,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise ValidationError(f"SKU '{sku}' is already registered") from exc

            row = conn.execute(
                "SELECT * FROM inventory_items WHERE sku = ?",
                (sku.strip(),),
            ).fetchone()
            return row_to_item(row)

    def get_item(self, sku: str) -> InventoryItem:
        """Fetch an inventory item by SKU."""
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM inventory_items WHERE sku = ?",
                (sku,),
            ).fetchone()
        if row is None:
            raise ItemNotFoundError(f"SKU '{sku}' not found")
        return row_to_item(row)

    def list_items(self) -> list[InventoryItem]:
        """Return all registered inventory items ordered by SKU."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM inventory_items ORDER BY sku ASC"
            ).fetchall()
        return [row_to_item(r) for r in rows]

    def get_reservation(self, reservation_id: str) -> Reservation:
        """Fetch a reservation by its reservation_id."""
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM reservations WHERE reservation_id = ?",
                (reservation_id,),
            ).fetchone()
        if row is None:
            raise ReservationNotFoundError(
                f"Reservation '{reservation_id}' not found"
            )
        return row_to_reservation(row)

    def reserve(
        self,
        order_id: str,
        sku: str,
        quantity: int,
        ttl_seconds: float = 900.0,
        now: datetime | None = None,
    ) -> Reservation:
        """Atomically reserve stock for an order. Idempotent on order_id."""
        if not order_id or not order_id.strip():
            raise ValidationError("order_id must be a non-empty string")
        if isinstance(quantity, bool) or quantity <= 0:
            raise ValidationError("quantity must be a positive integer")
        if isinstance(ttl_seconds, bool) or ttl_seconds <= 0:
            raise ValidationError("ttl_seconds must be positive")

        order_key = order_id.strip()
        ts = to_ist(now) if now is not None else now_ist()
        expires = ts + timedelta(seconds=ttl_seconds)

        with self._transaction() as conn:
            existing = conn.execute(
                "SELECT * FROM reservations WHERE order_id = ?",
                (order_key,),
            ).fetchone()
            if existing is not None:
                return row_to_reservation(existing)

            item_row = conn.execute(
                "SELECT * FROM inventory_items WHERE sku = ?",
                (sku,),
            ).fetchone()
            if item_row is None:
                raise ItemNotFoundError(f"SKU '{sku}' not found")

            available_qty = item_row["available_qty"]
            if available_qty < quantity:
                raise InsufficientStockError(
                    f"Insufficient stock for '{sku}': requested {quantity}, available {available_qty}"
                )

            cursor = conn.execute(
                """
                UPDATE inventory_items
                SET available_qty = available_qty - ?,
                    reserved_qty  = reserved_qty + ?,
                    version       = version + 1,
                    updated_at    = ?
                WHERE sku = ? AND version = ? AND available_qty >= ?
                """,
                (
                    quantity,
                    quantity,
                    ts.isoformat(),
                    sku,
                    item_row["version"],
                    quantity,
                ),
            )
            if cursor.rowcount != 1:
                raise ConcurrencyConflictError(
                    f"Concurrent modification detected while reserving '{sku}'"
                )

            reservation_id = str(uuid.uuid4())
            unit_price_paise = item_row["unit_price_paise"]
            total_amount_paise = unit_price_paise * quantity

            conn.execute(
                """
                INSERT INTO reservations (
                    reservation_id, order_id, sku, quantity,
                    unit_price_paise, total_amount_paise,
                    status, created_at, expires_at, updated_at, release_reason
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
                """,
                (
                    reservation_id,
                    order_key,
                    sku,
                    quantity,
                    unit_price_paise,
                    total_amount_paise,
                    ReservationStatus.PENDING.value,
                    ts.isoformat(),
                    expires.isoformat(),
                    ts.isoformat(),
                ),
            )
            res_row = conn.execute(
                "SELECT * FROM reservations WHERE reservation_id = ?",
                (reservation_id,),
            ).fetchone()
            return row_to_reservation(res_row)

    def confirm(
        self,
        reservation_id: str,
        now: datetime | None = None,
    ) -> Reservation:
        """Confirm a PENDING reservation, permanently allocating stock."""
        ts = to_ist(now) if now is not None else now_ist()

        expired_at: datetime | None = None
        with self._transaction() as conn:
            res_row = conn.execute(
                "SELECT * FROM reservations WHERE reservation_id = ?",
                (reservation_id,),
            ).fetchone()
            if res_row is None:
                raise ReservationNotFoundError(
                    f"Reservation '{reservation_id}' not found"
                )

            status = ReservationStatus(res_row["status"])
            if status != ReservationStatus.PENDING:
                raise InvalidReservationStateError(
                    f"Cannot confirm reservation '{reservation_id}' in state {status.value}"
                )

            expires_at = datetime.fromisoformat(res_row["expires_at"])
            if ts >= expires_at:
                self._expire_single_locked(conn, res_row, ts)
                expired_at = expires_at
            else:
                item_row = conn.execute(
                    "SELECT version FROM inventory_items WHERE sku = ?",
                    (res_row["sku"],),
                ).fetchone()
                qty = res_row["quantity"]

                cursor = conn.execute(
                    """
                    UPDATE inventory_items
                    SET reserved_qty  = reserved_qty - ?,
                        confirmed_qty = confirmed_qty + ?,
                        version       = version + 1,
                        updated_at    = ?
                    WHERE sku = ? AND version = ? AND reserved_qty >= ?
                    """,
                    (qty, qty, ts.isoformat(), res_row["sku"], item_row["version"], qty),
                )
                if cursor.rowcount != 1:
                    raise ConcurrencyConflictError(
                        f"Concurrent modification detected while confirming '{reservation_id}'"
                    )

                conn.execute(
                    """
                    UPDATE reservations
                    SET status = ?, updated_at = ?
                    WHERE reservation_id = ?
                    """,
                    (ReservationStatus.CONFIRMED.value, ts.isoformat(), reservation_id),
                )
                updated = conn.execute(
                    "SELECT * FROM reservations WHERE reservation_id = ?",
                    (reservation_id,),
                ).fetchone()
                return row_to_reservation(updated)

        raise InvalidReservationStateError(
            f"Reservation '{reservation_id}' has expired at {format_datetime_in(expired_at)}"
        )

    def release(
        self,
        reservation_id: str,
        reason: str = "cancelled",
        now: datetime | None = None,
    ) -> Reservation:
        """Manually release a PENDING reservation and restore available stock."""
        ts = to_ist(now) if now is not None else now_ist()

        with self._transaction() as conn:
            res_row = conn.execute(
                "SELECT * FROM reservations WHERE reservation_id = ?",
                (reservation_id,),
            ).fetchone()
            if res_row is None:
                raise ReservationNotFoundError(
                    f"Reservation '{reservation_id}' not found"
                )

            status = ReservationStatus(res_row["status"])
            if status != ReservationStatus.PENDING:
                raise InvalidReservationStateError(
                    f"Cannot release reservation '{reservation_id}' in state {status.value}"
                )

            item_row = conn.execute(
                "SELECT version FROM inventory_items WHERE sku = ?",
                (res_row["sku"],),
            ).fetchone()
            qty = res_row["quantity"]

            cursor = conn.execute(
                """
                UPDATE inventory_items
                SET reserved_qty  = reserved_qty - ?,
                    available_qty = available_qty + ?,
                    version       = version + 1,
                    updated_at    = ?
                WHERE sku = ? AND version = ? AND reserved_qty >= ?
                """,
                (qty, qty, ts.isoformat(), res_row["sku"], item_row["version"], qty),
            )
            if cursor.rowcount != 1:
                raise ConcurrencyConflictError(
                    f"Concurrent modification detected while releasing '{reservation_id}'"
                )

            conn.execute(
                """
                UPDATE reservations
                SET status = ?, updated_at = ?, release_reason = ?
                WHERE reservation_id = ?
                """,
                (
                    ReservationStatus.RELEASED.value,
                    ts.isoformat(),
                    reason,
                    reservation_id,
                ),
            )
            updated = conn.execute(
                "SELECT * FROM reservations WHERE reservation_id = ?",
                (reservation_id,),
            ).fetchone()
            return row_to_reservation(updated)

    def release_expired(self, now: datetime | None = None) -> ExpiryRunResult:
        """Release all PENDING reservations whose expires_at <= now."""
        ts = to_ist(now) if now is not None else now_ist()

        with self._transaction() as conn:
            pending_rows = conn.execute(
                "SELECT * FROM reservations WHERE status = ?",
                (ReservationStatus.PENDING.value,),
            ).fetchall()

            expired_rows = [
                row
                for row in pending_rows
                if datetime.fromisoformat(row["expires_at"]) <= ts
            ]

            if not expired_rows:
                return ExpiryRunResult(
                    checked_at=ts,
                    released_count=0,
                    released_units=0,
                    released_reservation_ids=(),
                )

            qty_by_sku: dict[str, int] = {}
            released_ids: list[str] = []
            total_units = 0

            for row in expired_rows:
                sku = row["sku"]
                qty = row["quantity"]
                qty_by_sku[sku] = qty_by_sku.get(sku, 0) + qty
                released_ids.append(row["reservation_id"])
                total_units += qty

            for sku, qty in qty_by_sku.items():
                item_row = conn.execute(
                    "SELECT version FROM inventory_items WHERE sku = ?",
                    (sku,),
                ).fetchone()
                cursor = conn.execute(
                    """
                    UPDATE inventory_items
                    SET reserved_qty  = reserved_qty - ?,
                        available_qty = available_qty + ?,
                        version       = version + 1,
                        updated_at    = ?
                    WHERE sku = ? AND version = ? AND reserved_qty >= ?
                    """,
                    (qty, qty, ts.isoformat(), sku, item_row["version"], qty),
                )
                if cursor.rowcount != 1:
                    raise ConcurrencyConflictError(
                        f"Concurrent modification detected during expiry for '{sku}'"
                    )

            placeholders = ",".join("?" for _ in released_ids)
            conn.execute(
                f"""
                UPDATE reservations
                SET status = ?, updated_at = ?, release_reason = 'ttl_expired'
                WHERE reservation_id IN ({placeholders})
                """,
                [ReservationStatus.EXPIRED.value, ts.isoformat(), *released_ids],
            )

            return ExpiryRunResult(
                checked_at=ts,
                released_count=len(released_ids),
                released_units=total_units,
                released_reservation_ids=tuple(released_ids),
            )

    def _expire_single_locked(
        self,
        conn: sqlite3.Connection,
        res_row: sqlite3.Row,
        ts: datetime,
    ) -> None:
        """Expire a single reservation inside an active transaction."""
        qty = res_row["quantity"]
        sku = res_row["sku"]
        item_row = conn.execute(
            "SELECT version FROM inventory_items WHERE sku = ?",
            (sku,),
        ).fetchone()
        conn.execute(
            """
            UPDATE inventory_items
            SET reserved_qty  = reserved_qty - ?,
                available_qty = available_qty + ?,
                version       = version + 1,
                updated_at    = ?
            WHERE sku = ? AND version = ? AND reserved_qty >= ?
            """,
            (qty, qty, ts.isoformat(), sku, item_row["version"], qty),
        )
        conn.execute(
            """
            UPDATE reservations
            SET status = ?, updated_at = ?, release_reason = 'ttl_expired'
            WHERE reservation_id = ?
            """,
            (
                ReservationStatus.EXPIRED.value,
                ts.isoformat(),
                res_row["reservation_id"],
            ),
        )

    def format_inventory_report(self, now: datetime | None = None) -> str:
        """Render an India-locale formatted inventory report (₹, IST, DD/MM/YYYY, lakh/crore)."""
        ts = to_ist(now) if now is not None else now_ist()
        items = self.list_items()
        lines = [
            "Heritage Hotel Group — Inventory Report",
            f"Generated: {format_datetime_in(ts)} (Date: {format_date_in(ts)})",
            "-" * 72,
        ]
        if not items:
            lines.append("No inventory items registered.")
            return "\n".join(lines)

        total_confirmed_value_paise = 0
        for item in items:
            confirmed_val = item.confirmed_qty * item.unit_price_paise
            total_confirmed_value_paise += confirmed_val
            lines.append(
                f"{item.sku} | {item.name} ({item.property_name}) | "
                f"Rate: {item.unit_price_inr} | "
                f"Avail: {format_indian_number(item.available_qty)} / "
                f"Res: {format_indian_number(item.reserved_qty)} / "
                f"Conf: {format_indian_number(item.confirmed_qty)} / "
                f"Total: {format_indian_number(item.total_qty)}"
            )

        lines.append("-" * 72)
        lines.append(
            f"Total Confirmed Revenue: {format_inr(total_confirmed_value_paise)}"
        )
        return "\n".join(lines)
