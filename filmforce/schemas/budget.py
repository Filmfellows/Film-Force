"""Typed schemas for production budgeting, country rate cards, and Chief AD chat/decisions."""
from __future__ import annotations

from pydantic import BaseModel, Field


class RateCard(BaseModel):
    """Editable daily/flat production rate card (country- and currency-aware)."""

    country: str = "US"
    currency: str = "USD"
    cast_day_rate: float = Field(default=600.0, ge=0)
    extra_day_rate: float = Field(default=150.0, ge=0)
    crew_day_rate: float = Field(default=2800.0, ge=0)
    equipment_day_rate: float = Field(default=1200.0, ge=0)
    location_day_rate: float = Field(default=900.0, ge=0)
    company_move_fee: float = Field(default=350.0, ge=0)
    sfx_scene_fee: float = Field(default=750.0, ge=0)
    stunt_safety_fee: float = Field(default=1000.0, ge=0)
    magic_hour_premium_pct: float = Field(default=15.0, ge=0, le=100)
    contingency_pct: float = Field(default=10.0, ge=0, le=50)
    budget_cap: float | None = Field(default=None, ge=0)


class BudgetLineItem(BaseModel):
    category: str
    label: str
    quantity: float
    unit: str
    unit_rate: float
    total: float


class BudgetEstimate(BaseModel):
    country: str = "US"
    currency: str = "USD"
    days: int
    actor_days: int
    company_moves: int
    line_items: list[BudgetLineItem] = Field(default_factory=list)
    subtotal: float
    contingency: float
    grand_total: float
    over_cap: bool = False
    cap_delta: float = 0.0
    notes: list[str] = Field(default_factory=list)
