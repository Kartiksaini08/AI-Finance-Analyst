from app.services.ai_module import _generate_text, _provider_ready


def build_rebalancing_plan(snapshot):
    holdings = snapshot.get("holdings", [])
    total_value = snapshot.get("total_value", 0) or 0
    if not holdings or total_value <= 0:
        return {
            "summary": "Add holdings before requesting rebalancing suggestions.",
            "suggestions": [],
            "sector_notes": [],
            "target_max_allocation": 0,
        }

    count = len(holdings)
    target_max_allocation = 40 if count <= 3 else 30 if count <= 6 else 25
    target_allocation = round(100 / count, 2)

    suggestions = []
    for item in sorted(holdings, key=lambda entry: entry["allocation_pct"], reverse=True):
        allocation = item.get("allocation_pct", 0)
        gap = round(allocation - target_allocation, 2)
        action = "Hold steady"
        if allocation > target_max_allocation:
            action = "Trim on strength"
        elif allocation < max(target_allocation / 2, 5):
            action = "Only add if conviction is high"

        target_value = round(total_value * (target_allocation / 100), 2)
        value_gap = round(item.get("value", 0) - target_value, 2)

        suggestions.append({
            "ticker": item.get("ticker"),
            "sector": item.get("sector"),
            "allocation_pct": allocation,
            "target_allocation_pct": target_allocation,
            "allocation_gap_pct": gap,
            "value_gap": value_gap,
            "action": action,
        })

    sector_notes = []
    for sector in snapshot.get("sector_exposure", []):
        allocation = sector.get("allocation_pct", 0)
        if allocation >= 45:
            note = "Sector is highly concentrated."
        elif allocation >= 30:
            note = "Sector is meaningful and worth monitoring."
        else:
            note = "Sector weight looks more balanced."
        sector_notes.append({
            "sector": sector.get("sector"),
            "allocation_pct": allocation,
            "note": note,
        })

    summary = (
        f"Largest holding is {snapshot.get('largest_holding', {}).get('ticker', 'N/A')} at "
        f"{snapshot.get('largest_holding', {}).get('allocation_pct', 0)}%. "
        f"Risk label: {snapshot.get('risk_label', 'N/A')}."
    )

    return {
        "summary": summary,
        "suggestions": suggestions,
        "sector_notes": sector_notes,
        "target_max_allocation": target_max_allocation,
    }


def ai_rebalancing_suggestions(snapshot, plan):
    if not snapshot.get("holdings"):
        return "Add holdings before requesting rebalancing suggestions."

    if not _provider_ready():
        return _fallback_rebalancing_text(plan)

    holdings_text = "\n".join(
        f"- {item['ticker']}: allocation={item['allocation_pct']}%, sector={item['sector']}, beta={item.get('beta')}, value={item['value']}"
        for item in snapshot.get("holdings", [])
    )
    suggestions_text = "\n".join(
        f"- {item['ticker']}: action={item['action']}, current={item['allocation_pct']}%, target={item['target_allocation_pct']}%"
        for item in plan.get("suggestions", [])[:6]
    )
    sector_text = "\n".join(
        f"- {item['sector']}: allocation={item['allocation_pct']}%, note={item['note']}"
        for item in plan.get("sector_notes", [])
    )

    prompt = f"""
Review this portfolio rebalancing plan for a retail investor.

Portfolio:
total_value={snapshot.get('total_value')}
risk_label={snapshot.get('risk_label')}
average_beta={snapshot.get('average_beta')}

Holdings:
{holdings_text}

Suggested actions:
{suggestions_text}

Sector notes:
{sector_text}

Return exactly these four section headings in plain text, in this exact order:

Summary
Strengths
Risks
Next actions

Formatting rules:
- Put each heading on its own line with no markdown symbols, numbers, or bold markers.
- Under Summary, write 2 to 3 short sentences about the rebalance picture.
- Under Strengths, provide 2 to 4 bullet points starting with "- ".
- Under Risks, provide 2 to 4 bullet points starting with "- ".
- Under Next actions, provide exactly 3 bullet points starting with "- ".
- Mention overweight and underweight positions inside Strengths or Risks where appropriate.
- Keep every bullet practical and specific to the portfolio data above.
- Do not add any extra sections, disclaimers, or closing note outside those four headings.

Do not guarantee returns and do not present any action as certainty.
"""

    try:
        response = _generate_text(
            "You are a practical portfolio strategist. Keep rebalancing advice cautious, specific, and easy to apply.",
            prompt,
            max_output_tokens=700,
        )
        return _ensure_rebalance_mentions(response, plan)
    except Exception:
        return _fallback_rebalancing_text(plan)


def _fallback_rebalancing_text(plan):
    top = plan.get("suggestions", [])[:3]
    if not top:
        return "Add holdings before requesting rebalancing suggestions."

    overweight = [item for item in top if item["allocation_gap_pct"] > 0]
    underweight = [item for item in top if item["allocation_gap_pct"] < 0]
    lines = [
        "Summary",
        "",
        f"Rebalancing suggestions are running in fallback mode. {plan.get('summary', '')}",
        "",
        "Strengths",
    ]
    for item in top[:2]:
        lines.append(
            f"- {item['ticker']} already has a defined action: {item['action']}."
        )
    lines.extend([
        "",
        "Risks",
    ])
    if overweight:
        for item in overweight[:2]:
            lines.append(
                f"- {item['ticker']} is above target by {item['allocation_gap_pct']}% and may be driving concentration."
            )
    elif underweight:
        for item in underweight[:2]:
            lines.append(
                f"- {item['ticker']} sits below target by {abs(item['allocation_gap_pct'])}% and may stay too small to matter."
            )
    else:
        lines.append("- Current holdings look close to the target weights in this fallback review.")
    lines.extend([
        "",
        "Next actions",
    ])
    for item in top[:3]:
        lines.append(
            f"- Review {item['ticker']} against its target weight of {item['target_allocation_pct']}% before making any change."
        )
    return "\n".join(lines)


def _ensure_rebalance_mentions(text, plan):
    suggestions = plan.get("suggestions", [])
    if not suggestions:
        return text

    lead_ticker = suggestions[0].get("ticker")
    if not lead_ticker or lead_ticker in text:
        return text

    return (
        f"{text}\n\n"
        f"Next actions detail\n"
        f"- Review {lead_ticker} first because it is the lead rebalance candidate in this plan."
    )
