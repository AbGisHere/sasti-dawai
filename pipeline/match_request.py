"""Request model for POST /match (validation + length caps)."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from pipeline.corrections import CorrectionIn
from pipeline.models import ExtractedMedicine

MAX_MEDICINES = 30
MAX_CORRECTIONS = 60
MAX_STR = 200


class MedicineIn(ExtractedMedicine):
    # extra="ignore": the frontend may echo back whole /process objects
    model_config = ConfigDict(extra="ignore", str_max_length=MAX_STR)


class MatchRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    medicines: list[MedicineIn] = Field(max_length=MAX_MEDICINES)
    corrections: list[CorrectionIn] = Field(default_factory=list)

    @field_validator("corrections", mode="before")
    @classmethod
    def _lenient_corrections(cls, raw: Any) -> list[CorrectionIn]:
        # the log is best-effort: malformed entries are skipped, never fail the match
        if not isinstance(raw, list):
            return []
        out = []
        for item in raw[:MAX_CORRECTIONS]:
            try:
                out.append(CorrectionIn.model_validate(item))
            except ValidationError:
                continue
        return out

    @field_validator("medicines")
    @classmethod
    def _drop_blank(cls, meds: list[MedicineIn]) -> list[MedicineIn]:
        # a row with no brand name carries nothing to match
        return [m for m in meds if m.brand_name.strip()]
