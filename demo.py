"""Quick runnable demo of the Heritage Hotel Group Inventory Reservation Engine."""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from inventory_engine import (
    ExpiryWorker,
    InsufficientStockError,
    InventoryReservationEngine,
)


def main() -> None:
    with InventoryReservationEngine(":memory:") as engine:
        engine.register_item(
            sku="JAI-SUITE-ROYAL",
            name="Royal Heritage Suite",
            property_name="Rambagh Heritage Palace, Jaipur",
            total_qty=5,
            unit_price_paise=4500000,  # ₹45,000.00
        )
        engine.register_item(
            sku="UDA-LAKE-VILLA",
            name="Lake Pichola Heritage Villa",
            property_name="Taj Lakefront Heritage, Udaipur",
            total_qty=3,
            unit_price_paise=12500000,  # ₹1,25,000.00
        )

        r1 = engine.reserve("ORD-2026-001", "JAI-SUITE-ROYAL", 2, ttl_seconds=300)
        engine.confirm(r1.reservation_id)
        print(f"Confirmed {r1.order_id}: {r1.total_amount_inr}")

        r2 = engine.reserve("ORD-2026-002", "UDA-LAKE-VILLA", 2, ttl_seconds=0.2)
        print(f"Pending   {r2.order_id}: {r2.total_amount_inr} (expires in 0.2s)")

        try:
            engine.reserve("ORD-2026-003", "UDA-LAKE-VILLA", 2, ttl_seconds=60)
        except InsufficientStockError as exc:
            print(f"Blocked oversell: {exc}")

        worker = ExpiryWorker(engine, interval_seconds=0.1)
        worker.start()
        time.sleep(0.35)
        worker.stop()

        print("\nAfter background expiry sweep:")
        print(engine.format_inventory_report())


if __name__ == "__main__":
    main()
