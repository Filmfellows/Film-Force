"""Deterministic production budget calculator using an editable RateCard."""
from __future__ import annotations

from filmforce.schemas.breakdown import SceneBreakdown
from filmforce.schemas.budget import BudgetEstimate, BudgetLineItem, RateCard
from filmforce.schemas.schedule import Schedule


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
    notes: list[str] = [
        "All totals are calculated deterministically in Python from your rate card.",
        "Estimates exclude post-production, music licensing, insurance, and festival fees.",
    ]
    if magic_days > 0:
        notes.append(f"Includes magic-hour premium for {magic_days} dawn/dusk shoot day(s).")
    if rc.budget_cap is not None:
        cap_delta = round(grand_total - rc.budget_cap, 2)
        over_cap = grand_total > rc.budget_cap
        if over_cap:
            notes.append(f"ALERT: Estimate exceeds budget cap by {rc.currency} {cap_delta:,.2f}.")

    return BudgetEstimate(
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
