"""Offline SoilGrids estimates keyed by the verified IGN demo identity."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError, model_validator

SNAPSHOT = Path("soilgrids/demo_topsoil_ph.json")
SOIL_PROFILE_SNAPSHOT = Path("soilgrids/demo_soil_profile.json")
STANDARD_DEPTHS = ((0, 5), (5, 15), (15, 30), (30, 60), (60, 100), (100, 200))
PHValue = Annotated[float, Field(strict=True, allow_inf_nan=False, ge=0, le=14)]
_Texture = Annotated[float, Field(strict=True, allow_inf_nan=False, ge=0, le=100)]
_Carbon = Annotated[float, Field(strict=True, allow_inf_nan=False, ge=0, le=1000)]


class TopsoilPH(BaseModel):
    min_ph: PHValue
    max_ph: PHValue
    method: Literal["polygon", "point"]


def topsoil_for(data_dir: Path, ign_key: str) -> TopsoilPH | None:
    try:
        rows = json.loads((data_dir / SNAPSHOT).read_text(encoding="utf-8"))
        if not isinstance(rows, dict) or ign_key not in rows:
            return None
        estimate = TopsoilPH.model_validate(rows[ign_key])
    except (OSError, UnicodeError, json.JSONDecodeError, ValidationError):
        return None

    return estimate if estimate.min_ph <= estimate.max_ph else None


def _ordered(pair: tuple[float, float]) -> tuple[float, float]:
    if pair[0] > pair[1]:
        raise ValueError("range minimum exceeds maximum")
    return pair


type _Range[T] = Annotated[tuple[T, T], AfterValidator(_ordered)]
type _AtDepths[T] = Annotated[list[_Range[T]], Field(min_length=6, max_length=6)]


class _Layers(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ph: _AtDepths[PHValue]
    sand: _AtDepths[_Texture]
    silt: _AtDepths[_Texture]
    clay: _AtDepths[_Texture]
    organic_carbon: _AtDepths[_Carbon]


class _ParcelSoil(BaseModel):
    model_config = ConfigDict(extra="forbid")

    method: Literal["polygon", "point"]
    layers: _Layers


class _Provenance(BaseModel):
    dataset: Literal["ISRIC SoilGrids 2.0"]
    provider: Literal["SoilHive"]
    provider_dataset_id: Literal[19]
    source_url: Literal["https://doi.org/10.5194/soil-7-217-2021"]
    license: Literal["CC BY 4.0"]
    license_url: Literal["https://creativecommons.org/licenses/by/4.0/"]
    resolution_m: Literal[250]
    retrieved_date: date


class _Units(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ph: Literal["pH"]
    sand: Literal["% by mass"]
    silt: Literal["% by mass"]
    clay: Literal["% by mass"]
    organic_carbon: Literal["g/kg"]


class _ProfileSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1]
    reference: Literal["IGN RPG 2024"]
    provenance: _Provenance
    depths_cm: tuple[tuple[int, int], ...]
    units: _Units
    parcels: dict[str, _ParcelSoil]

    @model_validator(mode="after")
    def _standard_depths(self) -> _ProfileSnapshot:
        if self.depths_cm != STANDARD_DEPTHS:
            raise ValueError("expected the six ordered SoilGrids depth intervals")
        return self


def soil_profile_for(data_dir: Path, ign_key: str) -> tuple[_ProfileSnapshot, _ParcelSoil] | None:
    try:
        snapshot = _ProfileSnapshot.model_validate_json(
            (data_dir / SOIL_PROFILE_SNAPSHOT).read_bytes()
        )
    except (OSError, ValidationError):
        return None

    parcel = snapshot.parcels.get(ign_key)
    return (snapshot, parcel) if parcel is not None else None
