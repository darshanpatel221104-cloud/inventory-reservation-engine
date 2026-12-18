"""Domain exceptions for the Inventory Reservation Engine."""


class InventoryError(Exception):
    """Base exception for all inventory reservation errors."""


class ValidationError(InventoryError):
    """Raised when input arguments fail domain validation."""


class ItemNotFoundError(InventoryError):
    """Raised when a requested SKU does not exist."""


class ReservationNotFoundError(InventoryError):
    """Raised when a requested reservation ID does not exist."""


class InsufficientStockError(InventoryError):
    """Raised when available stock is lower than the requested quantity."""


class InvalidReservationStateError(InventoryError):
    """Raised when a state transition is invalid (e.g., confirming an expired reservation)."""


class ConcurrencyConflictError(InventoryError):
    """Raised when an optimistic version check detects a concurrent modification."""
