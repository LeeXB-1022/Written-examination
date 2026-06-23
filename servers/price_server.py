"""
LME / Commodity Price MCP Server (Port 8003)
Tools: get_price(commodity) / get_trend(commodity, days)
"""

import random
import time
from datetime import datetime, timedelta
from fastmcp import FastMCP

mcp = FastMCP("LME Price MCP", version="1.0.0")

# ---------------------------------------------------------------------------
# yfinance ticker mapping
# ---------------------------------------------------------------------------
TICKER_MAP = {
    "copper": "HG=F",
    "zinc": "ZNC=F",
    "nickel": "NI=F",
    "lithium": "ALB",  # Albemarle as lithium proxy
}

# ---------------------------------------------------------------------------
# Fallback simulated prices (US$/metric ton for metals, US$/tonne LCE for lithium)
# These reflect mid-2024 market levels.
# ---------------------------------------------------------------------------
FALLBACK_PRICES = {
    "copper": {"price": 9500.0, "unit": "USD/tonne"},
    "zinc": {"price": 2800.0, "unit": "USD/tonne"},
    "nickel": {"price": 16500.0, "unit": "USD/tonne"},
    "lithium": {"price": 12000.0, "unit": "USD/tonne LCE"},
}

COMMODITY_ALIASES = {
    "copper": ["copper", "cu", "hg"],
    "zinc": ["zinc", "zn"],
    "nickel": ["nickel", "ni"],
    "lithium": ["lithium", "li"],
}


def _resolve_commodity(name: str) -> str | None:
    """Resolve commodity name from possible aliases."""
    n = name.strip().lower()
    for standard, aliases in COMMODITY_ALIASES.items():
        if n in aliases:
            return standard
    return None


def _fetch_yfinance(commodity: str) -> dict | None:
    """Try to fetch live price from yfinance. Returns None on failure."""
    try:
        ticker_symbol = TICKER_MAP.get(commodity)
        if not ticker_symbol:
            return None

        import yfinance as yf

        ticker = yf.Ticker(ticker_symbol)
        # Use fast_info for quick price access
        try:
            info = ticker.fast_info
            price = getattr(info, "last_price", None) or getattr(info, "regular_market_previous_close", None) or getattr(info, "previous_close", None)
        except Exception:
            info = ticker.history(period="1d")
            if not info.empty:
                price = float(info["Close"].iloc[-1])
            else:
                return None

        if price is None or price <= 0:
            return None

        return {
            "commodity": commodity,
            "price": round(float(price), 2),
            "unit": FALLBACK_PRICES[commodity]["unit"],
            "source": "yfinance (live)",
            "timestamp": datetime.now().isoformat(),
        }
    except Exception:
        return None


def _simulate_price(commodity: str) -> dict:
    """Return a realistic simulated price."""
    base = FALLBACK_PRICES[commodity]
    noise = random.uniform(-0.03, 0.03)  # ±3% noise
    return {
        "commodity": commodity,
        "price": round(base["price"] * (1 + noise), 2),
        "unit": base["unit"],
        "source": "simulated (fallback)",
        "timestamp": datetime.now().isoformat(),
    }


def _simulate_trend(commodity: str, days: int) -> dict:
    """Generate a simulated price trend with realistic random walk."""
    base = FALLBACK_PRICES[commodity]["price"]
    dates: list[str] = []
    prices: list[float] = []

    current = base
    rng = random.Random(hash(commodity) + days)  # deterministic per commodity+days

    for i in range(days):
        date = datetime.now() - timedelta(days=days - 1 - i)
        dates.append(date.strftime("%Y-%m-%d"))
        # Random walk with mean-reversion
        change = rng.uniform(-0.02, 0.02)
        current = current * (1 + change)
        # Mean-revert toward base
        current = current * 0.95 + base * 0.05
        prices.append(round(current, 2))

    return {
        "commodity": commodity,
        "unit": FALLBACK_PRICES[commodity]["unit"],
        "dates": dates,
        "prices": prices,
        "source": "simulated",
    }


# ---------------------------------------------------------------------------
# Tool: get_price
# ---------------------------------------------------------------------------
@mcp.tool()
def get_price(commodity: str) -> dict:
    """
    Get the current (or latest available) price for a commodity.

    Supported commodities: copper, zinc, nickel, lithium

    Args:
        commodity: One of 'copper', 'zinc', 'nickel', 'lithium'

    Returns:
        dict with keys: commodity, price, unit, source, timestamp
    """
    standard = _resolve_commodity(commodity)
    if standard is None:
        return {
            "error": f"Unsupported commodity: '{commodity}'. Supported: copper, zinc, nickel, lithium",
            "commodity": commodity,
        }

    # Try yfinance first
    try:
        live = _fetch_yfinance(standard)
        if live:
            return live
    except Exception:
        pass

    # Fallback to simulated
    return _simulate_price(standard)


# ---------------------------------------------------------------------------
# Tool: get_trend
# ---------------------------------------------------------------------------
@mcp.tool()
def get_trend(commodity: str, days: int = 30) -> dict:
    """
    Get a price trend (dates + prices) for a commodity over recent days.

    Args:
        commodity: One of 'copper', 'zinc', 'nickel', 'lithium'
        days:     Number of days to include (max 90, default 30)

    Returns:
        dict with keys: commodity, unit, dates[], prices[], source
    """
    standard = _resolve_commodity(commodity)
    if standard is None:
        return {
            "error": f"Unsupported commodity: '{commodity}'. Supported: copper, zinc, nickel, lithium",
            "commodity": commodity,
        }

    days = min(max(days, 1), 90)

    # Try yfinance for real historical data
    try:
        ticker_symbol = TICKER_MAP.get(standard)
        if ticker_symbol:
            import yfinance as yf

            ticker = yf.Ticker(ticker_symbol)
            end = datetime.now()
            start = end - timedelta(days=days + 5)  # extra padding for non-trading days
            hist = ticker.history(start=start.strftime("%Y-%m-%d"), end=end.strftime("%Y-%m-%d"))
            if not hist.empty:
                dates_list = [str(d.date()) for d in hist.index][-days:]
                prices_list = [round(float(p), 2) for p in hist["Close"].tolist()][-days:]
                return {
                    "commodity": standard,
                    "unit": FALLBACK_PRICES[standard]["unit"],
                    "dates": dates_list,
                    "prices": prices_list,
                    "source": "yfinance (live)",
                }
    except Exception:
        pass

    # Fallback to simulated
    return _simulate_trend(standard, days)


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    mcp.run(transport="sse", host="0.0.0.0", port=8003)
