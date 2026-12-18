"""India-locale utilities: IST timezone, DD/MM/YYYY dates, lakh/crore numbers, and INR (₹)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30), name="IST")


def now_ist() -> datetime:
    """Return the current timezone-aware datetime in IST (UTC+05:30)."""
    return datetime.now(tz=IST)


def to_ist(dt: datetime) -> datetime:
    """Convert a datetime to IST. Naive datetimes are treated as UTC."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(IST)


def format_date_in(dt: datetime) -> str:
    """Format a datetime as DD/MM/YYYY in IST."""
    return to_ist(dt).strftime("%d/%m/%Y")


def format_datetime_in(dt: datetime) -> str:
    """Format a datetime as 'DD/MM/YYYY HH:MM:SS IST'."""
    return to_ist(dt).strftime("%d/%m/%Y %H:%M:%S IST")


def format_indian_number(value: int | float, decimals: int | None = None) -> str:
    """Format a number using the Indian numbering system (lakh/crore grouping).

    Examples:
        1000 -> '1,000'
        100000 -> '1,00,000'
        12345678 -> '1,23,45,678'
        123456.78 -> '1,23,456.78'
    """
    if isinstance(value, bool):
        raise TypeError("Boolean is not a valid numeric value")

    sign = "-" if value < 0 else ""
    abs_val = abs(value)

    if decimals is not None:
        formatted = f"{abs_val:.{decimals}f}"
        int_part, _, frac_part = formatted.partition(".")
    elif isinstance(value, int):
        int_part = str(abs_val)
        frac_part = ""
    else:
        formatted = str(abs_val)
        int_part, _, frac_part = formatted.partition(".")

    if len(int_part) <= 3:
        grouped = int_part
    else:
        last_three = int_part[-3:]
        rest = int_part[:-3]
        pairs: list[str] = []
        while len(rest) > 2:
            pairs.append(rest[-2:])
            rest = rest[:-2]
        if rest:
            pairs.append(rest)
        grouped = ",".join(reversed(pairs)) + "," + last_three

    if frac_part:
        return f"{sign}{grouped}.{frac_part}"
    return f"{sign}{grouped}"


def format_inr(paise: int, show_paise: bool = True) -> str:
    """Format an integer amount in paise as Indian Rupees (₹) with lakh/crore grouping.

    Examples:
        format_inr(12500000) -> '₹1,25,000.00'
        format_inr(12500000, show_paise=False) -> '₹1,25,000'
        format_inr(-50050) -> '-₹500.50'
    """
    if isinstance(paise, bool) or not isinstance(paise, int):
        raise TypeError("paise must be an integer")

    sign = "-" if paise < 0 else ""
    abs_paise = abs(paise)
    rupees, rem_paise = divmod(abs_paise, 100)
    grouped_rupees = format_indian_number(rupees)

    if show_paise:
        return f"{sign}₹{grouped_rupees}.{rem_paise:02d}"
    return f"{sign}₹{grouped_rupees}"
