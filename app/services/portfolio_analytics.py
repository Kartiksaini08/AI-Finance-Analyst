from collections import defaultdict

from app.models.models import Holding, Transaction
from app.utils.utils import as_number, get_many_stock_data


def user_holdings_query(username):
    return Holding.query.filter_by(username=username)


def build_portfolio_snapshot(username):
    holdings = user_holdings_query(username).order_by(Holding.ticker).all()
    items = []
    sector_totals = defaultdict(float)
    total_value = 0.0
    beta_weighted_sum = 0.0
    beta_weighted_value = 0.0
    total_cost_basis = 0.0
    total_unrealized_pnl = 0.0
    has_cost_basis = False
    stock_map = {
        stock["ticker"]: stock
        for stock in get_many_stock_data([holding.ticker for holding in holdings])
    }

    for holding in holdings:
        stock_data = stock_map.get(holding.ticker, {"ticker": holding.ticker, "price": "N/A"})
        raw_price = stock_data.get("price")
        price = as_number(raw_price, 0.0)
        value = round(price * holding.quantity, 2)
        average_cost = as_number(holding.average_cost)
        cost_basis = round(average_cost * holding.quantity, 2) if average_cost is not None else None
        unrealized_pnl = round(value - cost_basis, 2) if cost_basis is not None else None
        unrealized_return_pct = (
            round((unrealized_pnl / cost_basis) * 100, 2)
            if cost_basis and unrealized_pnl is not None
            else None
        )
        sector = stock_data.get("sector") or "N/A"
        beta = as_number(stock_data.get("beta"))

        total_value += value
        sector_totals[sector] += value

        if cost_basis is not None:
            has_cost_basis = True
            total_cost_basis += cost_basis
            total_unrealized_pnl += unrealized_pnl or 0

        if beta is not None and value > 0:
            beta_weighted_sum += beta * value
            beta_weighted_value += value

        items.append({
            "id": holding.id,
            "ticker": holding.ticker,
            "quantity": holding.quantity,
            "price": raw_price if as_number(raw_price) is not None else "N/A",
            "value": value,
            "average_cost": round(average_cost, 2) if average_cost is not None else "N/A",
            "cost_basis": cost_basis,
            "unrealized_pnl": unrealized_pnl,
            "unrealized_return_pct": unrealized_return_pct,
            "sector": sector,
            "pe_ratio": stock_data.get("pe_ratio", "N/A"),
            "beta": stock_data.get("beta", "N/A"),
            "data_source": stock_data.get("data_source", "N/A"),
            "cache_status": stock_data.get("cache_status", "fallback"),
            "is_stale": stock_data.get("is_stale", False),
            "last_refreshed_at": stock_data.get("last_refreshed_at"),
        })

    total_value = round(total_value, 2)

    for item in items:
        item["allocation_pct"] = round((item["value"] / total_value) * 100, 2) if total_value else 0

    sector_exposure = [
        {
            "sector": sector,
            "value": round(value, 2),
            "allocation_pct": round((value / total_value) * 100, 2) if total_value else 0,
        }
        for sector, value in sorted(sector_totals.items(), key=lambda entry: entry[1], reverse=True)
    ]

    largest_holding = max(items, key=lambda item: item["value"], default=None)
    pnl_items = [item for item in items if item["unrealized_pnl"] is not None]
    best_performer = max(pnl_items, key=lambda item: item["unrealized_return_pct"] or -999999, default=None)
    worst_performer = min(pnl_items, key=lambda item: item["unrealized_return_pct"] or 999999, default=None)
    average_beta = round(beta_weighted_sum / beta_weighted_value, 2) if beta_weighted_value else "N/A"
    concentration_pct = largest_holding["allocation_pct"] if largest_holding else 0
    total_return_pct = (
        round((total_unrealized_pnl / total_cost_basis) * 100, 2)
        if total_cost_basis
        else None
    )
    recent_transactions = (
        Transaction.query
        .filter_by(username=username)
        .order_by(Transaction.created_at.desc())
        .limit(8)
        .all()
    )

    if not items:
        risk_score = "N/A"
        risk_label = "No holdings"
    elif concentration_pct >= 50 or (isinstance(average_beta, (int, float)) and average_beta >= 1.4):
        risk_score = "High"
        risk_label = "Concentrated or high beta"
    elif concentration_pct >= 30 or (isinstance(average_beta, (int, float)) and average_beta >= 1.1):
        risk_score = "Moderate"
        risk_label = "Watch concentration"
    else:
        risk_score = "Lower"
        risk_label = "More balanced"

    return {
        "username": username,
        "total_value": total_value,
        "holdings": items,
        "holdings_count": len(items),
        "total_cost_basis": round(total_cost_basis, 2) if has_cost_basis else None,
        "total_unrealized_pnl": round(total_unrealized_pnl, 2) if has_cost_basis else None,
        "total_return_pct": total_return_pct,
        "best_performer": best_performer,
        "worst_performer": worst_performer,
        "recent_transactions": recent_transactions,
        "sector_exposure": sector_exposure,
        "largest_holding": largest_holding,
        "average_beta": average_beta,
        "risk_score": risk_score,
        "risk_label": risk_label,
    }
