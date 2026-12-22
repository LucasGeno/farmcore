"""Read fixed-vintage IGN comparisons for a verified seed identity."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, Field, ValidationError

HISTORY_FILE = Path("ign/demo_parcel_history.json")

# Presentation rule to exclude incidental overlaps (see sample-data/README.md).
DISPLAY_MIN_IOU = 0.01
Fraction = Annotated[float, Field(strict=True, allow_inf_nan=False, ge=0, le=1)]
Vintage = Literal["2022", "2023"]
YearKind = Literal["unchanged", "changed", "multiple", "none"]


class Candidate(BaseModel):
    """One overlapping parcel from a historical vintage."""

    id: Annotated[str, Field(pattern=r"^[0-9]+$")]
    iou: Fraction
    current_coverage: Fraction
    candidate_coverage: Fraction


class YearSummary(BaseModel):
    year: int
    kind: YearKind
    candidates: list[Candidate]


class IGNHistory(BaseModel):
    """What the history partial renders: one summary per queried vintage."""

    reference_year: int
    years: list[YearSummary]


class _Document(BaseModel):
    schema_version: Literal[1]
    reference_year: Literal[2024]
    parcels: dict[str, dict[Vintage, list[Candidate]]]


def _summaries(by_year: dict[Vintage, list[Candidate]]) -> list[YearSummary]:
    summaries: list[YearSummary] = []
    for year_text in sorted(by_year, reverse=True):
        display = sorted(
            (c for c in by_year[year_text] if c.iou >= DISPLAY_MIN_IOU),
            key=lambda c: c.iou,
            reverse=True,
        )
        if not display:
            kind: YearKind = "none"
        elif len(display) >= 2:
            kind = "multiple"
        elif round(display[0].iou * 100, 1) == 100:
            kind = "unchanged"
        else:
            kind = "changed"
        summaries.append(YearSummary(year=int(year_text), kind=kind, candidates=display))
    return summaries


def history_for(data_dir: Path, ign_key: str) -> IGNHistory | None:
    try:
        document = _Document.model_validate_json((data_dir / HISTORY_FILE).read_bytes())
    except (OSError, ValidationError):
        return None

    by_year = document.parcels.get(ign_key)
    if not by_year:
        return None
    return IGNHistory(reference_year=document.reference_year, years=_summaries(by_year))
