# Design Note: Inventory Reservation Engine — Hospitality

## 1. Context & Goal
This module powers inventory reservations for a **Heritage Hotel Group** (e.g., heritage suites, banquet halls, curated experiences, and room add-ons). It ensures that:
- Stock is reserved atomically against incoming orders.
- **No overselling** occurs even under heavy concurrent booking requests.
- Stale (`PENDING`) reservations that are not confirmed within their TTL are **automatically released** by a background worker.
- All monetary values, timestamps, dates, and quantities adhere to **India-locale conventions** (`₹`, `IST` / `UTC+05:30`, `DD/MM/YYYY`, and Indian lakh/crore numbering).

---

## 2. Data Model

All state is persisted in SQLite (WAL mode) with integer minor units (`paise`) for currency and UTC-normalized ISO-8601 timestamps converted to `IST` (`UTC+05:30`) at presentation/API boundaries.

### `inventory_items`
| Column | Type | Notes |
| --- | --- | --- |
| `sku` | `TEXT PRIMARY KEY` | Unique item identifier (e.g., `JAI-SUITE-ROYAL`) |
| `name` | `TEXT NOT NULL` | Human-readable name |
| `property_name` | `TEXT NOT NULL` | Heritage property name (e.g., `Rambagh Heritage Palace, Jaipur`) |
| `total_qty` | `INTEGER NOT NULL` | Total physical capacity (`>= 0`) |
| `available_qty` | `INTEGER NOT NULL` | Currently unreserved stock (`>= 0`) |
| `reserved_qty` | `INTEGER NOT NULL` | Currently held in `PENDING` reservations (`>= 0`) |
| `confirmed_qty` | `INTEGER NOT NULL` | Permanently allocated to `CONFIRMED` orders (`>= 0`) |
| `unit_price_paise` | `INTEGER NOT NULL` | Price per unit in paise (`100 paise = ₹1`) |
| `version` | `INTEGER NOT NULL` | Optimistic locking version, incremented on every mutation |
| `updated_at` | `TEXT NOT NULL` | Last update timestamp (IST ISO-8601) |

**Invariant:** At all times, for every SKU:
$$\text{available\_qty} + \text{reserved\_qty} + \text{confirmed\_qty} = \text{total\_qty}$$
with $\text{available\_qty} \ge 0$, $\text{reserved\_qty} \ge 0$, $\text{confirmed\_qty} \ge 0$.

### `reservations`
| Column | Type | Notes |
| --- | --- | --- |
| `reservation_id` | `TEXT PRIMARY KEY` | UUID4 identifier |
| `order_id` | `TEXT UNIQUE NOT NULL` | Idempotency key from caller's order |
| `sku` | `TEXT NOT NULL` | Foreign key to `inventory_items.sku` |
| `quantity` | `INTEGER NOT NULL` | Reserved units (`> 0`) |
| `unit_price_paise` | `INTEGER NOT NULL` | Snapshot of unit price at reservation time |
| `total_amount_paise` | `INTEGER NOT NULL` | `quantity * unit_price_paise` |
| `status` | `TEXT NOT NULL` | `PENDING`, `CONFIRMED`, `RELEASED`, `EXPIRED` |
| `created_at` | `TEXT NOT NULL` | Creation time in IST |
| `expires_at` | `TEXT NOT NULL` | Expiry deadline in IST (`created_at + ttl_seconds`) |
| `updated_at` | `TEXT NOT NULL` | Last state transition timestamp in IST |
| `release_reason` | `TEXT` | Optional reason (`cancelled`, `ttl_expired`, etc.) |

---

## 3. Key Algorithms

### A. Concurrency-Safe Reservation (`reserve`)
1. **Validation & Idempotency:** Validate `quantity > 0` and `ttl_seconds > 0`. Check if `order_id` already exists; if so, return the existing reservation without double-reserving.
2. **Serialized Write + Optimistic Version Check:**
   - Acquire an in-process `RLock` and open a SQLite `BEGIN IMMEDIATE` transaction (preventing concurrent read-then-write races across threads/connections).
   - Read current `available_qty` and `version` for `sku`.
   - If `available_qty < quantity`, roll back and raise `InsufficientStockError`.
   - Execute a guarded conditional update:
     ```sql
     UPDATE inventory_items
     SET available_qty = available_qty - ?,
         reserved_qty  = reserved_qty + ?,
         version       = version + 1,
         updated_at    = ?
     WHERE sku = ? AND version = ? AND available_qty >= ?
     ```
   - Verify `rowcount == 1` (if `0`, raise `ConcurrencyConflictError` and roll back).
   - Insert the `PENDING` reservation row and commit.

### B. Confirmation & Manual Release (`confirm` / `release`)
- **`confirm(reservation_id)`:** Inside `BEGIN IMMEDIATE`, verify status is `PENDING` and `now < expires_at`. If already expired, transition to `EXPIRED`, restore `available_qty`, commit, and raise `InvalidReservationStateError`. Otherwise, move `quantity` from `reserved_qty` to `confirmed_qty`, increment `version`, and mark `CONFIRMED`.
- **`release(reservation_id)`:** Inside `BEGIN IMMEDIATE`, verify status is `PENDING`, move `quantity` from `reserved_qty` back to `available_qty`, increment `version`, and mark `RELEASED`.

### C. Background Expiry Job (`ExpiryWorker` + `release_expired`)
- A daemon thread wakes up every `interval_seconds` (using `threading.Event.wait(interval)` for responsive shutdown).
- Each tick calls `engine.release_expired()`, which runs inside `BEGIN IMMEDIATE`:
  1. Selects all `PENDING` reservations where `expires_at <= now`.
  2. Aggregates expired quantities per `sku`.
  3. Restores `available_qty += qty` and decrements `reserved_qty -= qty` (incrementing `version`) for each affected SKU.
  4. Updates matching reservations to `EXPIRED` with `release_reason = 'ttl_expired'`.
  5. Commits atomically so partial expiry never leaves stock out of sync.

---

## 4. Edge Cases Considered
- **Concurrent burst on last unit:** 50 threads requesting 1 unit when 10 exist -> exactly 10 succeed, 40 receive `InsufficientStockError`, `available_qty == 0`.
- **Duplicate / retried order requests:** Same `order_id` returns the original reservation idempotently without deducting stock twice.
- **Confirming an expired reservation before the worker runs:** `confirm()` checks `expires_at` eagerly; if expired, it releases stock immediately and rejects confirmation.
- **Double release or release after confirm:** Guarded by state machine (`PENDING` -> `CONFIRMED` | `RELEASED` | `EXPIRED`); terminal states reject further transitions with `InvalidReservationStateError`.
- **Clock & timezone consistency:** All timestamps are stored with explicit `+05:30` (`IST`) offset using `datetime.fromisoformat()`, avoiding naive-datetime bugs on Windows/Linux.
- **Currency precision:** All calculations use integer `paise`; formatting converts `paise` to `₹` with Indian lakh/crore grouping (`1,25,000.00`).
