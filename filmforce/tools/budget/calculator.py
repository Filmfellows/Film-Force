"""Deterministic production budget calculator with country-specific rate cards.

Note: baseline indie/short-film rates are rough starting estimates only; line producers
should adjust individual figures on the editable rate card for their market and union tier.
"""
from __future__ import annotations

from typing import Any

from filmforce.schemas.breakdown import SceneBreakdown
from filmforce.schemas.budget import BudgetEstimate, BudgetLineItem, RateCard
from filmforce.schemas.schedule import Schedule

COUNTRY_PRESETS: dict[str, dict[str, Any]] = {
    "US": {
        "name": "United States",
        "currency": "USD",
        "symbol": "$",
        "rates": {
            "country": "US",
            "currency": "USD",
            "cast_day_rate": 600.0,
            "extra_day_rate": 150.0,
            "crew_day_rate": 2800.0,
            "equipment_day_rate": 1200.0,
            "location_day_rate": 900.0,
            "company_move_fee": 350.0,
            "sfx_scene_fee": 750.0,
            "stunt_safety_fee": 1000.0,
            "magic_hour_premium_pct": 15.0,
            "contingency_pct": 10.0,
        },
    },
    "IN": {
        "name": "India",
        "currency": "INR",
        "symbol": "₹",
        "rates": {
            "country": "IN",
            "currency": "INR",
            "cast_day_rate": 15000.0,
            "extra_day_rate": 1500.0,
            "crew_day_rate": 65000.0,
            "equipment_day_rate": 40000.0,
            "location_day_rate": 25000.0,
            "company_move_fee": 8000.0,
            "sfx_scene_fee": 18000.0,
            "stunt_safety_fee": 22000.0,
            "magic_hour_premium_pct": 15.0,
            "contingency_pct": 12.0,
        },
    },
    "GB": {
        "name": "United Kingdom",
        "currency": "GBP",
        "symbol": "£",
        "rates": {
            "country": "GB",
            "currency": "GBP",
            "cast_day_rate": 480.0,
            "extra_day_rate": 125.0,
            "crew_day_rate": 2300.0,
            "equipment_day_rate": 980.0,
            "location_day_rate": 750.0,
            "company_move_fee": 290.0,
            "sfx_scene_fee": 620.0,
            "stunt_safety_fee": 820.0,
            "magic_hour_premium_pct": 15.0,
            "contingency_pct": 10.0,
        },
    },
    "SG": {
        "name": "Singapore",
        "currency": "SGD",
        "symbol": "S$",
        "rates": {
            "country": "SG",
            "currency": "SGD",
            "cast_day_rate": 700.0,
            "extra_day_rate": 160.0,
            "crew_day_rate": 3200.0,
            "equipment_day_rate": 1500.0,
            "location_day_rate": 1100.0,
            "company_move_fee": 400.0,
            "sfx_scene_fee": 900.0,
            "stunt_safety_fee": 1150.0,
            "magic_hour_premium_pct": 15.0,
            "contingency_pct": 10.0,
        },
    },
    "CA": {
        "name": "Canada",
        "currency": "CAD",
        "symbol": "C$",
        "rates": {
            "country": "CA",
            "currency": "CAD",
            "cast_day_rate": 750.0,
            "extra_day_rate": 180.0,
            "crew_day_rate": 3400.0,
            "equipment_day_rate": 1450.0,
            "location_day_rate": 1050.0,
            "company_move_fee": 420.0,
            "sfx_scene_fee": 900.0,
            "stunt_safety_fee": 1200.0,
            "magic_hour_premium_pct": 15.0,
            "contingency_pct": 10.0,
        },
    },
    "AU": {
        "name": "Australia",
        "currency": "AUD",
        "symbol": "A$",
        "rates": {
            "country": "AU",
            "currency": "AUD",
            "cast_day_rate": 850.0,
            "extra_day_rate": 210.0,
            "crew_day_rate": 3900.0,
            "equipment_day_rate": 1650.0,
            "location_day_rate": 1200.0,
            "company_move_fee": 480.0,
            "sfx_scene_fee": 1000.0,
            "stunt_safety_fee": 1350.0,
            "magic_hour_premium_pct": 15.0,
            "contingency_pct": 10.0,
        },
    },
    "EU": {
        "name": "Europe (Eurozone)",
        "currency": "EUR",
        "symbol": "€",
        "rates": {
            "country": "EU",
            "currency": "EUR",
            "cast_day_rate": 520.0,
            "extra_day_rate": 130.0,
            "crew_day_rate": 2500.0,
            "equipment_day_rate": 1050.0,
            "location_day_rate": 800.0,
            "company_move_fee": 310.0,
            "sfx_scene_fee": 680.0,
            "stunt_safety_fee": 880.0,
            "magic_hour_premium_pct": 15.0,
            "contingency_pct": 10.0,
        },
    },
    "JP": {
        "name": "Japan",
        "currency": "JPY",
        "symbol": "¥",
        "rates": {
            "country": "JP",
            "currency": "JPY",
            "cast_day_rate": 75000.0,
            "extra_day_rate": 16000.0,
            "crew_day_rate": 360000.0,
            "equipment_day_rate": 170000.0,
            "location_day_rate": 120000.0,
            "company_move_fee": 45000.0,
            "sfx_scene_fee": 95000.0,
            "stunt_safety_fee": 130000.0,
            "magic_hour_premium_pct": 15.0,
            "contingency_pct": 10.0,
        },
    },
}

_COUNTRY_ALIASES = {
    "united states": "US",
    "usa": "US",
    "u.s.": "US",
    "america": "US",
    "india": "IN",
    "inr": "IN",
    "rupee": "IN",
    "rupees": "IN",
    "united kingdom": "GB",
    "uk": "GB",
    "britain": "GB",
    "england": "GB",
    "gbp": "GB",
    "singapore": "SG",
    "sgd": "SG",
    "canada": "CA",
    "cad": "CA",
    "australia": "AU",
    "aud": "AU",
    "europe": "EU",
    "euro": "EU",
    "eur": "EU",
    "eurozone": "EU",
    "japan": "JP",
    "jpy": "JP",
    "yen": "JP",
}


def resolve_country_code(name_or_code: str) -> str | None:
    raw = (name_or_code or "").strip()
    if not raw:
        return None
    up = raw.upper()
    if up in COUNTRY_PRESETS:
        return up
    return _COUNTRY_ALIASES.get(raw.lower())


def rate_card_for_country(country_code: str, *, preserve_cap: float | None = None) -> RateCard:
    code = resolve_country_code(country_code)
    if not code:
        raise ValueError(f"Unsupported country preset '{country_code}'. Supported: {', '.join(COUNTRY_PRESETS)}.")
    data = dict(COUNTRY_PRESETS[code]["rates"])
    data["budget_cap"] = preserve_cap
    return RateCard.model_validate(data)


def list_country_presets() -> list[dict[str, Any]]:
    return [
        {
            "code": code,
            "name": meta["name"],
            "currency": meta["currency"],
            "symbol": meta["symbol"],
            "rates": meta["rates"],
        }
        for code, meta in COUNTRY_PRESETS.items()
    ]


def estimate_budget(
    schedule: Schedule,
    breakdowns: list[SceneBreakdown],
    rate_card: RateCard | None = None,
) -> BudgetEstimate:
    """Compute itemized above/below-the-line estimate directly from schedule & breakdowns."""
    rc = rate_card or RateCard()
    days = schedule.total_days
    actor_days = sum(len(d.cast) for d in schedule.days)
    company_moves = sum(d.company_moves for d in schedule.days)
    magic_days = sum(1 for d in schedule.days if d.light == "magic")
    location_days = sum(len(d.locations) for d in schedule.days)
    sfx_scenes = sum(1 for b in breakdowns if b.sfx)
    stunt_or_safety_scenes = sum(1 for b in breakdowns if b.stunts or b.safety_notes)
    extra_mentions = sum(max(1, len(b.extras)) for b in breakdowns if b.extras)

    items: list[BudgetLineItem] = []

    def add(category: str, label: str, qty: float, unit: str, rate: float) -> None:
        if qty <= 0 or rate <= 0:
            return
        total = round(qty * rate, 2)
        items.append(
            BudgetLineItem(
                category=category,
                label=label,
                quantity=qty,
                unit=unit,
                unit_rate=round(rate, 2),
                total=total,
            )
        )

    add("Cast", "Principal cast day-players", actor_days, "actor-day", rc.cast_day_rate)
    add("Cast", "Background / extras allowance", extra_mentions * 5, "extra-day", rc.extra_day_rate)
    add("Crew", "Core crew package", days, "shoot-day", rc.crew_day_rate)
    add("Equipment", "Camera, grip & lighting package", days, "shoot-day", rc.equipment_day_rate)
    add("Locations", "Location permits & holds", location_days, "loc-day", rc.location_day_rate)
    add("Logistics", "Company moves", company_moves, "move", rc.company_move_fee)
    add("Effects", "Practical SFX & consumables", sfx_scenes, "scene", rc.sfx_scene_fee)
    add("Safety", "Safety officer / stunt prep", stunt_or_safety_scenes, "scene", rc.stunt_safety_fee)

    if magic_days > 0 and rc.magic_hour_premium_pct > 0:
        base_day = rc.crew_day_rate + rc.equipment_day_rate
        premium = round(base_day * (rc.magic_hour_premium_pct / 100.0), 2)
        add("Schedule", f"Magic-hour turnaround premium ({rc.magic_hour_premium_pct:.0f}%)", magic_days, "day", premium)

    subtotal = round(sum(i.total for i in items), 2)
    contingency = round(subtotal * (rc.contingency_pct / 100.0), 2)
    grand_total = round(subtotal + contingency, 2)

    over_cap = False
    cap_delta = 0.0
    country_name = COUNTRY_PRESETS.get(rc.country, {}).get("name", rc.country)
    notes: list[str] = [
        f"Baseline estimate for {country_name} ({rc.currency}); calculated deterministically in Python.",
        "Adjust individual rates below for local union tiers, city, and crew size.",
        "Excludes post-production, music licensing, insurance, and festival fees.",
    ]
    if magic_days > 0:
        notes.append(f"Includes magic-hour premium for {magic_days} dawn/dusk shoot day(s).")
    if rc.budget_cap is not None:
        cap_delta = round(grand_total - rc.budget_cap, 2)
        over_cap = grand_total > rc.budget_cap
        if over_cap:
            notes.append(f"ALERT: Estimate exceeds budget cap by {rc.currency} {cap_delta:,.2f}.")

    return BudgetEstimate(
        country=rc.country,
        currency=rc.currency,
        days=days,
        actor_days=actor_days,
        company_moves=company_moves,
        line_items=items,
        subtotal=subtotal,
        contingency=contingency,
        grand_total=grand_total,
        over_cap=over_cap,
        cap_delta=cap_delta,
        notes=notes,
    )
