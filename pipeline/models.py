"""Shared data contract for the whole pipeline. Every module imports from here.

Do not change field names without updating all modules and tests.
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

Confidence = Literal["high", "medium", "low"]
FoodRelation = Literal["after_food", "before_food", "with_food", "unspecified"]
Slot = Literal[
    "before_breakfast", "after_breakfast", "breakfast",
    "before_lunch", "after_lunch", "lunch",
    "before_dinner", "after_dinner", "dinner",
    "bedtime", "as_needed", "immediately",
]
# "breakfast" / "lunch" / "dinner" = food relation unspecified ("as directed").


# ---------- Step 1: extraction ----------
class ExtractedMedicine(BaseModel):
    raw_text: str
    brand_name: str
    strength: str = ""            # e.g. "40 mg", "" if not written
    form: str = ""                # e.g. "tablet", "capsule", "syrup"
    dose_pattern: str = ""        # e.g. "1-0-1", "½-0-½"
    frequency_raw: str = ""       # e.g. "OD", "BD", "HS"
    food_relation: FoodRelation = "unspecified"
    special_instructions: str = ""
    duration: str = ""            # e.g. "30 days"
    confidence: Confidence = "low"
    source: Literal["rules", "llm", "vision", "user"] = "rules"   # llm/vision capped at medium; "user" = typed/confirmed by the patient


class Extraction(BaseModel):
    is_prescription: bool
    medicines: list[ExtractedMedicine] = Field(default_factory=list)
    unreadable_segments: list[str] = Field(default_factory=list)


# ---------- Step 2: timing ----------
class ScheduleSlot(BaseModel):
    slot: Slot
    count: float = 1.0            # 0.5 for ½


class Timing(BaseModel):
    slots: list[ScheduleSlot] = Field(default_factory=list)
    doses_per_day: Optional[float] = None    # None if unknown / SOS
    as_directed: bool = False                # food relation unspecified
    needs_confirmation: bool = False         # unparseable -> "confirm timing with pharmacist"
    raw: str = ""                            # doctor's original text, always kept


# ---------- Step 3: composition ----------
class SaltComponent(BaseModel):
    salt: str                     # normalised salt name, e.g. "telmisartan"
    strength_value: Optional[float] = None   # canonical unit value
    strength_unit: Optional[str] = None      # canonical: "mg", "mcg", "ml", "%", "iu", "mg/ml", "mg/5ml"


class Composition(BaseModel):
    components: list[SaltComponent]
    form: str                     # normalised form: tablet, capsule, syrup, ...
    source: Literal["dataset", "dataset_fuzzy", "ai_inferred"]
    confidence: Confidence
    matched_brand: Optional[str] = None
    brand_price: Optional[float] = None      # INR per pack
    brand_pack_size: Optional[int] = None    # units per pack


# ---------- Step 4: generic ----------
class GenericProduct(BaseModel):
    drug_code: str
    name: str
    components: list[SaltComponent]
    form: str
    mrp: Optional[float] = None
    pack_size: Optional[int] = None


class MatchResult(BaseModel):
    generic: Optional[GenericProduct] = None
    reason: str                   # why matched / why not


# ---------- Step 5: result ----------
class Savings(BaseModel):
    monthly: Optional[float] = None
    yearly: Optional[float] = None
    note: str = ""


class MedicineResult(BaseModel):
    original: ExtractedMedicine
    composition: Optional[Composition] = None
    generic: Optional[GenericProduct] = None
    reason: str
    timing: Timing
    confidence: Confidence
    savings: Savings = Field(default_factory=Savings)


DISCLAIMER = (
    "Same medicine, different brand. Confirm with your doctor or pharmacist "
    "before switching. This is not medical advice."
)


class Result(BaseModel):
    is_prescription: bool
    medicines: list[MedicineResult] = Field(default_factory=list)
    schedule: dict[str, list[str]] = Field(default_factory=dict)   # slot -> display names
    total_savings: Savings = Field(default_factory=Savings)
    warnings: list[str] = Field(default_factory=list)
    disclaimer: str = DISCLAIMER
