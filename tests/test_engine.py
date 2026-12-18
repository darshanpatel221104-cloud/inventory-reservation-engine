"""Unit tests for InventoryReservationEngine lifecycle and invariants."""

import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from inventory_engine import (
    IST,
    InsufficientStockError,
    InvalidReservationStateError,
    InventoryReservationEngine,
    ItemNotFoundError,
    ReservationNotFoundError,
    ReservationStatus,
    ValidationError,
)


class TestInventoryReservationEngine(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = InventoryReservationEngine(":memory:")
        self.base_time = datetime(2026, 12, 18, 10, 0, 0, tzinfo=IST)
        self.engine.register_item(
            sku="JAI-SUITE-ROYAL",
            name="Royal Heritage Suite",
            property_name="Rambagh Heritage Palace, Jaipur",
            total_qty=5,
            unit_price_paise=4500000,  # ₹45,000.00
            now=self.base_time,
        )

    def tearDown(self) -> None:
        self.engine.close()

    def test_reserve_confirm_and_stock_accounting(self) -> None:
        res = self.engine.reserve(
            order_id="ORD-1001",
            sku="JAI-SUITE-ROYAL",
            quantity=2,
            ttl_seconds=600,
            now=self.base_time,
        )
        self.assertEqual(res.status, ReservationStatus.PENDING)
        self.assertEqual(res.total_amount_inr, "₹90,000.00")

        item = self.engine.get_item("JAI-SUITE-ROYAL")
        self.assertEqual(item.available_qty, 3)
        self.assertEqual(item.reserved_qty, 2)
        self.assertEqual(item.confirmed_qty, 0)

        confirmed = self.engine.confirm(
            res.reservation_id,
            now=self.base_time + timedelta(minutes=5),
        )
        self.assertEqual(confirmed.status, ReservationStatus.CONFIRMED)

        item = self.engine.get_item("JAI-SUITE-ROYAL")
        self.assertEqual(item.available_qty, 3)
        self.assertEqual(item.reserved_qty, 0)
        self.assertEqual(item.confirmed_qty, 2)

    def test_idempotent_reserve_by_order_id(self) -> None:
        r1 = self.engine.reserve("ORD-DUP", "JAI-SUITE-ROYAL", 2, now=self.base_time)
        r2 = self.engine.reserve("ORD-DUP", "JAI-SUITE-ROYAL", 2, now=self.base_time)
        self.assertEqual(r1.reservation_id, r2.reservation_id)
        item = self.engine.get_item("JAI-SUITE-ROYAL")
        self.assertEqual(item.available_qty, 3)
        self.assertEqual(item.reserved_qty, 2)

    def test_manual_release_restores_stock(self) -> None:
        res = self.engine.reserve("ORD-REL", "JAI-SUITE-ROYAL", 3, now=self.base_time)
        released = self.engine.release(
            res.reservation_id,
            reason="guest_cancelled",
            now=self.base_time + timedelta(minutes=2),
        )
        self.assertEqual(released.status, ReservationStatus.RELEASED)
        self.assertEqual(released.release_reason, "guest_cancelled")

        item = self.engine.get_item("JAI-SUITE-ROYAL")
        self.assertEqual(item.available_qty, 5)
        self.assertEqual(item.reserved_qty, 0)

    def test_confirming_expired_reservation_releases_stock_and_fails(self) -> None:
        res = self.engine.reserve(
            "ORD-EXP",
            "JAI-SUITE-ROYAL",
            2,
            ttl_seconds=300,
            now=self.base_time,
        )
        with self.assertRaises(InvalidReservationStateError):
            self.engine.confirm(
                res.reservation_id,
                now=self.base_time + timedelta(seconds=301),
            )

        updated = self.engine.get_reservation(res.reservation_id)
        self.assertEqual(updated.status, ReservationStatus.EXPIRED)
        item = self.engine.get_item("JAI-SUITE-ROYAL")
        self.assertEqual(item.available_qty, 5)
        self.assertEqual(item.reserved_qty, 0)

    def test_error_cases(self) -> None:
        with self.assertRaises(InsufficientStockError):
            self.engine.reserve("ORD-BIG", "JAI-SUITE-ROYAL", 6, now=self.base_time)

        with self.assertRaises(ItemNotFoundError):
            self.engine.reserve("ORD-NO-SKU", "UNKNOWN-SKU", 1, now=self.base_time)

        with self.assertRaises(ReservationNotFoundError):
            self.engine.confirm("missing-id", now=self.base_time)

        with self.assertRaises(ValidationError):
            self.engine.reserve("ORD-ZERO", "JAI-SUITE-ROYAL", 0, now=self.base_time)

    def test_india_locale_report_formatting(self) -> None:
        res = self.engine.reserve("ORD-RPT", "JAI-SUITE-ROYAL", 3, now=self.base_time)
        self.engine.confirm(res.reservation_id, now=self.base_time + timedelta(seconds=10))
        report = self.engine.format_inventory_report(now=self.base_time)
        self.assertIn("18/12/2026 10:00:00 IST", report)
        self.assertIn("18/12/2026", report)
        self.assertIn("₹45,000.00", report)
        self.assertIn("₹1,35,000.00", report)


if __name__ == "__main__":
    unittest.main()
