"""Domain models for the Inventory Reservation Engine."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum

from .locale_in import format_datetime_in, format_indian_number, format_inr


class ReservationStatus(str, Enum):
    """Lifecycle states of an inventory reservation."""

    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    RELEASED = "RELEASED"
    EXPIRED = "EXPIRED"


@dataclass(frozen=True)
class InventoryItem:
    """Represents a bookable inventory item at a heritage hotel property."""

    sku: str
    name: str
    property_name: str
    total_qty: int
    available_qty: int
    reserved_qty: int
    confirmed_qty: int
    unit_price_paise: int
    version: int
    updated_at: datetime

    @property
    def unit_price_inr(self) -> str:
        return format_inr(self.unit_price_paise)

    def to_display_dict(self) -> dict[str, str | int]:
        return {
            "sku": self.sku,
            "name": self.name,
            "property_name": self.property_name,
            "total_qty": format_indian_number(self.total_qty),
            "available_qty": format_indian_number(self.available_qty),
            "reserved_qty": format_indian_number(self.reserved_qty),
            "confirmed_qty": format_indian_number(self.confirmed_qty),
            "unit_price": self.unit_price_inr,
            "version": self.version,
            "updated_at": format_datetime_in(self.updated_at),
        }


@dataclass(frozen=True)
class Reservation:
    """Represents a stock reservation against a customer order."""

    reservation_id: str
    order_id: str
    sku: str
    quantity: int
    unit_price_paise: int
    total_amount_paise: int
    status: ReservationStatus
    created_at: datetime
    expires_at: datetime
    updated_at: datetime
    release_reason: str | None = None

    @property
    def total_amount_inr(self) -> str:
        return format_inr(self.total_amount_paise)

    def to_display_dict(self) -> dict[str, str | int | None]:
        return {
            "reservation_id": self.reservation_id,
            "order_id": self.order_id,
            "sku": self.sku,
            "quantity": format_indian_number(self.quantity),
            "total_amount": self.total_amount_inr,
            "status": self.status.value,
            "created_at": format_datetime_in(self.created_at),
            "expires_at": format_datetime_in(self.expires_at),
            "updated_at": format_datetime_in(self.updated_at),
            "release_reason": self.release_reason,
        }


@dataclass(frozen=True)
class ExpiryRunResult:
    """Summary of a single stale-reservation cleanup pass."""

    checked_at: datetime
    released_count: int
    released_units: int
    released_reservation_ids: tuple[str, ...]
