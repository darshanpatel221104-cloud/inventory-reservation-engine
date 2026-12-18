"""Concurrency stress tests and background ExpiryWorker tests."""

import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from inventory_engine import (
    ExpiryWorker,
    InsufficientStockError,
    InventoryReservationEngine,
    ReservationStatus,
)


class TestConcurrencyAndExpiry(unittest.TestCase):
    def test_parallel_orders_never_oversell(self) -> None:
        """Simulate 60 parallel order threads competing for 15 suites."""
        total_suites = 15
        num_threads = 60

        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = str(Path(tmpdir) / "hospitality.db")
            with InventoryReservationEngine(db_path) as engine:
                engine.register_item(
                    sku="UDA-LAKE-VILLA",
                    name="Lake Pichola Heritage Villa",
                    property_name="Taj Lakefront Heritage, Udaipur",
                    total_qty=total_suites,
                    unit_price_paise=8500000,  # ₹85,000.00
                )

                successes = []
                insufficient = []
                unexpected = []

                def place_order(idx: int) -> str:
                    res = engine.reserve(
                        order_id=f"ORD-PAR-{idx:03d}",
                        sku="UDA-LAKE-VILLA",
                        quantity=1,
                        ttl_seconds=120,
                    )
                    return res.reservation_id

                with ThreadPoolExecutor(max_workers=24) as pool:
                    futures = [pool.submit(place_order, i) for i in range(num_threads)]
                    for fut in as_completed(futures):
                        try:
                            successes.append(fut.result())
                        except InsufficientStockError:
                            insufficient.append(1)
                        except Exception as exc:  # pragma: no cover
                            unexpected.append(exc)

                self.assertEqual(unexpected, [])
                self.assertEqual(len(successes), total_suites)
                self.assertEqual(len(insufficient), num_threads - total_suites)

                item = engine.get_item("UDA-LAKE-VILLA")
                self.assertEqual(item.available_qty, 0)
                self.assertEqual(item.reserved_qty, total_suites)
                self.assertEqual(item.confirmed_qty, 0)
                self.assertEqual(
                    item.available_qty + item.reserved_qty + item.confirmed_qty,
                    item.total_qty,
                )

    def test_parallel_mixed_quantities_and_confirm_release(self) -> None:
        """Concurrent mixed-size reservations + confirmations + releases preserve invariants."""
        total_rooms = 25

        with InventoryReservationEngine(":memory:") as engine:
            engine.register_item(
                sku="JOD-FORT-ROOM",
                name="Mehrangarh View Chamber",
                property_name="Umaid Heritage Haveli, Jodhpur",
                total_qty=total_rooms,
                unit_price_paise=3200000,
            )

            confirmed_units = 0

            def worker_task(idx: int) -> int:
                qty = (idx % 3) + 1  # 1, 2, or 3 rooms
                try:
                    res = engine.reserve(
                        order_id=f"ORD-MIX-{idx:03d}",
                        sku="JOD-FORT-ROOM",
                        quantity=qty,
                        ttl_seconds=60,
                    )
                except InsufficientStockError:
                    return 0

                if idx % 2 == 0:
                    engine.confirm(res.reservation_id)
                    return qty
                engine.release(res.reservation_id, reason="guest_changed_dates")
                return 0

            with ThreadPoolExecutor(max_workers=16) as pool:
                results = list(pool.map(worker_task, range(50)))
                confirmed_units = sum(results)

            item = engine.get_item("JOD-FORT-ROOM")
            self.assertLessEqual(confirmed_units, total_rooms)
            self.assertEqual(item.confirmed_qty, confirmed_units)
            self.assertEqual(item.reserved_qty, 0)
            self.assertEqual(item.available_qty, total_rooms - confirmed_units)
            self.assertGreaterEqual(item.available_qty, 0)

    def test_background_expiry_worker_releases_stale_reservations(self) -> None:
        """Background ExpiryWorker automatically frees expired reservations."""
        with InventoryReservationEngine(":memory:") as engine:
            engine.register_item(
                sku="MYS-PALACE-HALL",
                name="Durbar Banquet Hall",
                property_name="Lalitha Heritage Palace, Mysuru",
                total_qty=4,
                unit_price_paise=15000000,  # ₹1,50,000.00
            )

            r_short_1 = engine.reserve("ORD-TTL-1", "MYS-PALACE-HALL", 2, ttl_seconds=0.15)
            r_short_2 = engine.reserve("ORD-TTL-2", "MYS-PALACE-HALL", 1, ttl_seconds=0.15)
            r_long = engine.reserve("ORD-TTL-3", "MYS-PALACE-HALL", 1, ttl_seconds=30.0)

            self.assertEqual(engine.get_item("MYS-PALACE-HALL").available_qty, 0)

            worker = ExpiryWorker(engine, interval_seconds=0.05)
            worker.start()
            try:
                deadline = time.monotonic() + 3.0
                while time.monotonic() < deadline:
                    item = engine.get_item("MYS-PALACE-HALL")
                    if item.available_qty == 3:
                        break
                    time.sleep(0.05)
            finally:
                worker.stop(timeout=2.0)

            item = engine.get_item("MYS-PALACE-HALL")
            self.assertEqual(item.available_qty, 3)
            self.assertEqual(item.reserved_qty, 1)

            self.assertEqual(
                engine.get_reservation(r_short_1.reservation_id).status,
                ReservationStatus.EXPIRED,
            )
            self.assertEqual(
                engine.get_reservation(r_short_2.reservation_id).status,
                ReservationStatus.EXPIRED,
            )
            self.assertEqual(
                engine.get_reservation(r_long.reservation_id).status,
                ReservationStatus.PENDING,
            )
            stats = worker.stats()
            self.assertGreaterEqual(stats.total_released_reservations, 2)
            self.assertEqual(stats.total_released_units, 3)


if __name__ == "__main__":
    unittest.main()
