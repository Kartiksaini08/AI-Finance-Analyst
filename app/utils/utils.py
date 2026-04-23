import yfinance as yf
import json
import os
import pandas as pd
import requests
import time
from datetime import datetime
from dotenv import load_dotenv
from flask import has_app_context
from pandas import Timestamp  

from app.extensions import db
from app.models.models import MarketQuote

load_dotenv()

ALPHA_VANTAGE_BASE_URL = "https://www.alphavantage.co/query"
ALPHA_VANTAGE_API_KEY = os.getenv("ALPHA_VANTAGE_API_KEY", "").strip()
MARKET_DATA_PROVIDER = os.getenv("MARKET_DATA_PROVIDER", "alphavantage").strip().lower()
ALPHA_VANTAGE_RATE_LIMIT_PAUSE_SECONDS = int(os.getenv("ALPHA_VANTAGE_RATE_LIMIT_PAUSE_SECONDS", "300"))
MARKET_QUOTE_CACHE_SECONDS = int(os.getenv("MARKET_QUOTE_CACHE_SECONDS", "900"))
MARKET_QUOTE_MAX_STALE_SECONDS = int(os.getenv("MARKET_QUOTE_MAX_STALE_SECONDS", "86400"))
_alpha_vantage_paused_until = 0

YFINANCE_CACHE_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "instance", "yfinance_cache")
)
os.makedirs(YFINANCE_CACHE_DIR, exist_ok=True)
yf.set_tz_cache_location(YFINANCE_CACHE_DIR)


def as_number(value, default=None):
    """
    Convert API values to numbers when possible.
    """
    return value if isinstance(value, (int, float)) else default


def _parse_float(value, default="N/A"):
    try:
        if value in (None, "", "None", "N/A", "-"):
            return default
        return round(float(value), 2)
    except (TypeError, ValueError):
        return default


def _has_alpha_vantage_key():
    return bool(ALPHA_VANTAGE_API_KEY) and not ALPHA_VANTAGE_API_KEY.startswith("<")


def _is_alpha_vantage_rate_limit(message):
    normalized = str(message).lower()
    return any(
        phrase in normalized
        for phrase in (
            "rate limit",
            "25 requests per day",
            "premium",
            "spreading out your free api requests",
        )
    )


def _alpha_vantage_is_paused():
    return time.time() < _alpha_vantage_paused_until


def _alpha_vantage_get(params):
    session = requests.Session()
    session.trust_env = False
    response = session.get(
        ALPHA_VANTAGE_BASE_URL,
        params={**params, "apikey": ALPHA_VANTAGE_API_KEY},
        timeout=20,
    )
    response.raise_for_status()
    data = response.json()

    if "Error Message" in data:
        raise RuntimeError(data["Error Message"])
    if "Note" in data:
        raise RuntimeError(data["Note"])
    if "Information" in data:
        raise RuntimeError(data["Information"])

    return data


def _fallback_stock_data(ticker):
    return {
        "ticker": ticker.upper(),
        "company": ticker.upper(),
        "price": "N/A",
        "change_pct": "N/A",
        "pe_ratio": "N/A",
        "beta": "N/A",
        "sector": "N/A",
        "history_json": None,
        "data_source": "fallback",
        "cache_status": "fallback",
        "is_stale": True,
        "last_refreshed_at": None,
        "quote_age_seconds": None,
    }


def _json_default(value):
    if isinstance(value, Timestamp):
        return value.isoformat()
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def _utcnow():
    return datetime.utcnow()


def _iso_or_none(value):
    return value.isoformat() if value else None


def _quote_age_seconds(quote):
    if not quote or not quote.last_refreshed_at:
        return None
    return max(0, int((_utcnow() - quote.last_refreshed_at).total_seconds()))


def _is_quote_fresh(quote):
    age_seconds = _quote_age_seconds(quote)
    return age_seconds is not None and age_seconds <= MARKET_QUOTE_CACHE_SECONDS


def _is_quote_usable_stale(quote):
    age_seconds = _quote_age_seconds(quote)
    return age_seconds is not None and age_seconds <= MARKET_QUOTE_MAX_STALE_SECONDS


def _with_market_metadata(stock_data, cache_status, is_stale, last_refreshed_at=None, quote_age_seconds=None):
    enriched = dict(stock_data)
    enriched["cache_status"] = cache_status
    enriched["is_stale"] = is_stale
    enriched["last_refreshed_at"] = _iso_or_none(last_refreshed_at)
    enriched["quote_age_seconds"] = quote_age_seconds

    base_source = enriched.get("data_source") or "Unknown"
    if is_stale and "stale" not in base_source.lower():
        enriched["data_source"] = f"{base_source} (stale cache)"
    elif not is_stale:
        enriched["data_source"] = base_source

    return enriched


def _quote_to_stock_data(quote, stale=False):
    history_json = None
    if quote.history_json:
        try:
            history_json = json.loads(quote.history_json)
        except json.JSONDecodeError:
            history_json = None

    stock_data = {
        "ticker": quote.ticker,
        "company": quote.company or quote.ticker,
        "price": quote.price if quote.price is not None else "N/A",
        "change_pct": quote.change_pct if quote.change_pct is not None else "N/A",
        "pe_ratio": quote.pe_ratio if quote.pe_ratio is not None else "N/A",
        "beta": quote.beta if quote.beta is not None else "N/A",
        "sector": quote.sector or "N/A",
        "history_json": history_json,
        "data_source": quote.data_source or "cache",
    }
    return _with_market_metadata(
        stock_data,
        cache_status="stale" if stale else "fresh",
        is_stale=stale,
        last_refreshed_at=quote.last_refreshed_at,
        quote_age_seconds=_quote_age_seconds(quote),
    )


def _get_quote_record(ticker):
    if not has_app_context():
        return None

    return MarketQuote.query.filter_by(ticker=ticker).first()


def _get_quote_records(tickers):
    if not has_app_context() or not tickers:
        return {}
    quotes = MarketQuote.query.filter(MarketQuote.ticker.in_(tickers)).all()
    return {quote.ticker: quote for quote in quotes}


def _get_cached_quote(ticker, allow_stale=False):
    quote = _get_quote_record(ticker)
    if not quote:
        return None

    if _is_quote_fresh(quote):
        return _quote_to_stock_data(quote, stale=False)

    if allow_stale and _is_quote_usable_stale(quote):
        return _quote_to_stock_data(quote, stale=True)

    return None


def _save_quote(ticker, stock_data):
    if not has_app_context():
        return

    price = as_number(stock_data.get("price"))
    if price is None:
        return

    quote = MarketQuote.query.filter_by(ticker=ticker).first()
    if not quote:
        quote = MarketQuote(ticker=ticker)
        db.session.add(quote)

    quote.company = stock_data.get("company") or ticker
    quote.price = price
    quote.change_pct = as_number(stock_data.get("change_pct"))
    quote.pe_ratio = as_number(stock_data.get("pe_ratio"))
    quote.beta = as_number(stock_data.get("beta"))
    quote.sector = stock_data.get("sector") if stock_data.get("sector") != "N/A" else None
    quote.history_json = json.dumps(stock_data.get("history_json"), default=_json_default) if stock_data.get("history_json") else None
    quote.data_source = stock_data.get("data_source")
    quote.last_refreshed_at = _utcnow()

    try:
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        print(f"[_save_quote] Failed to cache {ticker}: {e}")


def _fetch_stock_data_uncached(ticker):
    global _alpha_vantage_paused_until

    if MARKET_DATA_PROVIDER in ("alphavantage", "alpha_vantage", "alpha-vantage") and not _alpha_vantage_is_paused():
        try:
            return _get_stock_data_alpha_vantage(ticker)
        except Exception as e:
            print(f"[get_stock_data] Alpha Vantage failed for {ticker}: {e}")
            if _is_alpha_vantage_rate_limit(e):
                _alpha_vantage_paused_until = time.time() + ALPHA_VANTAGE_RATE_LIMIT_PAUSE_SECONDS

    try:
        return _get_stock_data_yfinance(ticker)
    except Exception as e:
        print(f"[get_stock_data] yfinance fallback failed for {ticker}: {e}")
        return _fallback_stock_data(ticker)


def _get_stock_data_alpha_vantage(ticker):
    if not _has_alpha_vantage_key():
        raise RuntimeError("ALPHA_VANTAGE_API_KEY is missing or still set to the placeholder value.")

    ticker = ticker.upper()
    daily_data = _alpha_vantage_get({
        "function": "TIME_SERIES_DAILY",
        "symbol": ticker,
        "outputsize": "compact",
    })
    overview = _alpha_vantage_get({
        "function": "OVERVIEW",
        "symbol": ticker,
    })

    series = daily_data.get("Time Series (Daily)")
    if not series:
        raise RuntimeError(f"No daily time series returned for {ticker}")

    dates = sorted(series.keys(), reverse=True)
    latest = series[dates[0]]
    previous = series[dates[1]] if len(dates) > 1 else None

    price = _parse_float(latest.get("4. close"))
    change_pct = "N/A"
    if previous and isinstance(price, (int, float)):
        previous_close = _parse_float(previous.get("4. close"), default=None)
        if previous_close:
            change_pct = round(((price - previous_close) / previous_close) * 100, 2)

    history_json = []
    for date in sorted(dates[:30]):
        row = series[date]
        history_json.append({
            "Date": date,
            "Open": _parse_float(row.get("1. open")),
            "High": _parse_float(row.get("2. high")),
            "Low": _parse_float(row.get("3. low")),
            "Close": _parse_float(row.get("4. close")),
            "Volume": int(float(row.get("5. volume", 0))),
        })

    return {
        "ticker": ticker,
        "company": overview.get("Name") or ticker,
        "price": price,
        "change_pct": change_pct,
        "pe_ratio": _parse_float(overview.get("PERatio")),
        "beta": _parse_float(overview.get("Beta")),
        "sector": overview.get("Sector") or overview.get("Industry") or "N/A",
        "history_json": history_json,
        "data_source": "Alpha Vantage",
        "provider": "alphavantage",
    }


def _get_stock_data_yfinance(ticker):
    stock = yf.Ticker(ticker)
    hist_df = stock.history(period="30d", interval="1d")

    price = "N/A"
    change_pct = "N/A"

    if not hist_df.empty:
        price_val = hist_df["Close"].iloc[-1]

        if len(hist_df) > 1:
            prev_close = hist_df["Close"].iloc[-2]

            if prev_close and prev_close != 0:
                change_pct_val = ((price_val - prev_close) / prev_close * 100)
                change_pct = round(change_pct_val, 2)

        price = round(price_val, 2)

    info = stock.info

    def safe_get_round(key, default="N/A"):
        val = info.get(key)
        return round(val, 2) if isinstance(val, (int, float)) else default

    return {
        "ticker": ticker.upper(),
        "company": info.get("longName", info.get("shortName", ticker.upper())),
        "price": price,
        "change_pct": change_pct,
        "pe_ratio": safe_get_round("trailingPE"),
        "beta": safe_get_round("beta"),
        "sector": info.get("sector", info.get("industry", "N/A")),
        "history_json": hist_df.reset_index().to_dict(orient="records") if not hist_df.empty else None,
        "data_source": "Yahoo Finance",
        "provider": "yfinance",
    }

# ---------------------------------------------------------------------
# Task 3: Create Utility Functions to Fetch, Analyze, and Format Stock Market Data
# ---------------------------------------------------------------------
def history_to_dataframe(history_json):
    if not history_json:
        return None
    try:
        # Load the data if it’s a JSON string; otherwise, use it directly
        data = history_json if isinstance(history_json, list) else json.loads(history_json)
        
        # Convert the list/dict data into a DataFrame
        df = pd.DataFrame(data)
        
        # Explicitly set 'Date' as index and convert it to a datetime type
        if 'Date' in df.columns:
            df.set_index('Date', inplace=True)
            df.index = pd.to_datetime(df.index, errors="coerce")
        
        # Ensure the data is sorted chronologically
        df.sort_index(inplace=True)
        return df
    except Exception as e:
        # Log errors during DataFrame conversion
        print(f"[history_to_dataframe] Error: {e}")
        return None

def get_stock_data(ticker):
    ticker = (ticker or "").strip().upper()

    if not ticker:
        return _fallback_stock_data("")

    cached = _get_cached_quote(ticker)
    if cached:
        return cached

    stock_data = _fetch_stock_data_uncached(ticker)
    if as_number(stock_data.get("price")) is not None:
        _save_quote(ticker, stock_data)
        return _with_market_metadata(
            stock_data,
            cache_status="live",
            is_stale=False,
            last_refreshed_at=_utcnow(),
            quote_age_seconds=0,
        )

    stale = _get_cached_quote(ticker, allow_stale=True)
    if stale:
        return stale

    return _with_market_metadata(
        stock_data,
        cache_status="fallback",
        is_stale=True,
    )


def get_many_stock_data(tickers):
    ordered_tickers = []
    seen = set()
    for ticker in tickers or []:
        clean = (ticker or "").strip().upper()
        if clean and clean not in seen:
            ordered_tickers.append(clean)
            seen.add(clean)

    if not ordered_tickers:
        return []

    quote_map = _get_quote_records(ordered_tickers)
    results = []

    for ticker in ordered_tickers:
        quote = quote_map.get(ticker)
        if quote and _is_quote_fresh(quote):
            results.append(_quote_to_stock_data(quote, stale=False))
            continue

        if quote and _is_quote_usable_stale(quote):
            live_data = _fetch_stock_data_uncached(ticker)
            if as_number(live_data.get("price")) is not None:
                _save_quote(ticker, live_data)
                results.append(_with_market_metadata(
                    live_data,
                    cache_status="live",
                    is_stale=False,
                    last_refreshed_at=_utcnow(),
                    quote_age_seconds=0,
                ))
            else:
                results.append(_quote_to_stock_data(quote, stale=True))
            continue

        results.append(get_stock_data(ticker))

    return results
