# Inventory Reservation Engine — Hospitality

A concurrency-safe, India-locale aware inventory reservation engine built for a **Heritage Hotel Group**. It reserves stock against orders, prevents overselling under parallel requests, and automatically releases stale reservations via a background worker.

See [DESIGN.md](DESIGN.md) for the data model, concurrency algorithm, and edge-case analysis.

---

## Features
- **Concurrency-safe reservations:** SQLite `BEGIN IMMEDIATE` transactions combined with optimistic `version` checks (`WHERE sku = ? AND version = ? AND available_qty >= ?`) and an in-process `RLock`.
- **Idempotent order handling:** Retried requests with the same `order_id` return the existing reservation without double-deducting stock.
- **Automatic expiry worker:** `ExpiryWorker` runs a daemon thread that periodically releases expired `PENDING` reservations and restores available stock.
- **India-locale aware everywhere:**
  - Currency stored in integer `paise` and formatted as `₹` with Indian lakh/crore grouping (e.g., `₹1,25,000.00`).
  - Timezone normalized to `IST` (`UTC+05:30`).
  - Dates formatted as `DD/MM/YYYY` and timestamps as `DD/MM/YYYY HH:MM:SS IST`.
- **Zero external dependencies:** Runs on Python 3.10+ standard library (`sqlite3`, `threading`, `unittest`).

---

## Project Structure
```text
inventory-reservation-engine/
├── DESIGN.md
├── README.md
├── pyproject.toml
├── demo.py
├── src/
│   └── inventory_engine/
│       ├── __init__.py
│       ├── engine.py
│       ├── exceptions.py
│       ├── locale_in.py
│       ├── models.py
│       ├── storage.py
│       └── worker.py
└── tests/
    ├── __init__.py
    ├── test_concurrency_and_expiry.py
    ├── test_engine.py
    └── test_locale_in.py
```

---

## Setup & Run Instructions

### Prerequisites
- Python **3.10+**

### 1. Clone & enter the repository
```bash
git clone <your-github-repo-url>
cd inventory-reservation-engine
```

*(Optional)* Install in editable mode:
```bash
pip install -e .
```

### 2. Run the automated test suite
```bash
python -m unittest discover -s tests -v
```

### 3. Run the interactive demo
```bash
python demo.py
```

---

## Quick Usage Example
```python
from inventory_engine import ExpiryWorker, InventoryReservationEngine

with InventoryReservationEngine("hospitality.db") as engine:
    engine.register_item(
        sku="JAI-SUITE-ROYAL",
        name="Royal Heritage Suite",
        property_name="Rambagh Heritage Palace, Jaipur",
        total_qty=10,
        unit_price_paise=4500000,  # ₹45,000.00
    )

    worker = ExpiryWorker(engine, interval_seconds=5.0)
    worker.start()

    reservation = engine.reserve(
        order_id="ORD-2026-001",
        sku="JAI-SUITE-ROYAL",
        quantity=2,
        ttl_seconds=900,
    )
    engine.confirm(reservation.reservation_id)
    print(engine.format_inventory_report())

    worker.stop()
```
