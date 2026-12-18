"""Tests for India-locale formatting (₹, IST, DD/MM/YYYY, lakh/crore)."""

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from inventory_engine.locale_in import (
    IST,
    format_date_in,
    format_datetime_in,
    format_indian_number,
    format_inr,
    to_ist,
)


class TestIndiaLocale(unittest.TestCase):
    def test_indian_number_grouping(self) -> None:
        self.assertEqual(format_indian_number(0), "0")
        self.assertEqual(format_indian_number(999), "999")
        self.assertEqual(format_indian_number(1000), "1,000")
        self.assertEqual(format_indian_number(12345), "12,345")
        self.assertEqual(format_indian_number(100000), "1,00,000")
        self.assertEqual(format_indian_number(1234567), "12,34,567")
        self.assertEqual(format_indian_number(12345678), "1,23,45,678")
        self.assertEqual(format_indian_number(-1234567), "-12,34,567")
        self.assertEqual(format_indian_number(123456.789, decimals=2), "1,23,456.79")

    def test_inr_formatting_from_paise(self) -> None:
        self.assertEqual(format_inr(0), "₹0.00")
        self.assertEqual(format_inr(4500000), "₹45,000.00")
        self.assertEqual(format_inr(12500000), "₹1,25,000.00")
        self.assertEqual(format_inr(1250000050), "₹1,25,00,000.50")
        self.assertEqual(format_inr(12500000, show_paise=False), "₹1,25,000")
        self.assertEqual(format_inr(-50050), "-₹500.50")

    def test_ist_conversion_and_ddmmyyyy(self) -> None:
        # 2026-12-18 20:00:00 UTC -> 2026-12-19 01:30:00 IST (next day in India!)
        utc_dt = datetime(2026, 12, 18, 20, 0, 0, tzinfo=timezone.utc)
        ist_dt = to_ist(utc_dt)
        self.assertEqual(ist_dt.tzinfo, IST)
        self.assertEqual(format_date_in(utc_dt), "19/12/2026")
        self.assertEqual(format_datetime_in(utc_dt), "19/12/2026 01:30:00 IST")


if __name__ == "__main__":
    unittest.main()
