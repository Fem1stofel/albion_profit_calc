"""Profit / ROI calculations."""

from __future__ import annotations


def calculate_profit(buy_price: int | float, sell_price: int | float, tax_rate: float = 6.5) -> dict:
    """Чистая прибыль с налогом на продажу (по умолчанию 6.5%)."""
    buy_price = float(buy_price)
    sell_price = float(sell_price)
    tax_multiplier = 1 - (tax_rate / 100)
    gross_profit = sell_price - buy_price
    tax_amount = sell_price * (tax_rate / 100)
    net_profit = (sell_price * tax_multiplier) - buy_price
    roi = (net_profit / buy_price * 100) if buy_price > 0 else 0

    return {
        "gross_profit": int(gross_profit),
        "tax": int(tax_amount),
        "net_profit": int(net_profit),
        "roi_percent": round(roi, 2),
    }
