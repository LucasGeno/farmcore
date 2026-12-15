"""Soil estimates through the existing parcel panel."""

from __future__ import annotations

import json
import re
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from farmcore.apps.fields.manifest import MANIFEST as FIELDS
from farmcore.apps.fields.seed import IGN_SOURCE
from farmcore.core.models.canonical import ExtId, Farm, Parcel
from farmcore.core.seed import ensure_default_farm
from farmcore.main import create_app
from tests.apps.operations.conftest import make_parcel

IGN_ID = "900002"

_DEPTHS = [[0, 5], [5, 15], [15, 30], [30, 60], [60, 100], [100, 200]]


def _profile_doc(method: str = "polygon") -> dict:
    """A synthetic snapshot in the approved compact schema, aligned to the six standard depths."""
    return {
        "schema_version": 1,
        "reference": "IGN RPG 2024",
        "provenance": {
            "dataset": "ISRIC SoilGrids 2.0",
            "provider": "SoilHive",
            "provider_dataset_id": 19,
            "source_url": "https://doi.org/10.5194/soil-7-217-2021",
            "license": "CC BY 4.0",
            "license_url": "https://creativecommons.org/licenses/by/4.0/",
            "resolution_m": 250,
            "retrieved_date": "2026-12-04",
            "derived_changes": "Model mean ranges; pH converted from pH x 10.",
            "range_description": "Each range spans the model cells that intersect the parcel.",
        },
        "depths_cm": [row.copy() for row in _DEPTHS],
        "units": {
            "ph": "pH",
            "sand": "% by mass",
            "silt": "% by mass",
            "clay": "% by mass",
            "organic_carbon": "g/kg",
        },
        "parcels": {
            IGN_ID: {
                "method": method,
                "layers": {
                    "ph": [[6.5, 6.8], [6.6, 6.9], [6.7, 7.0], [6.8, 7.1], [6.8, 7.1], [6.8, 7.1]],
                    "sand": [
                        [38.0, 42.0],
                        [36.0, 40.0],
                        [34.0, 38.0],
                        [32.0, 36.0],
                        [30.0, 34.0],
                        [28.0, 32.0],
                    ],
                    "silt": [
                        [35.0, 39.0],
                        [34.0, 38.0],
                        [33.0, 37.0],
                        [32.0, 36.0],
                        [31.0, 35.0],
                        [30.0, 34.0],
                    ],
                    "clay": [
                        [20.0, 24.0],
                        [23.0, 27.0],
                        [26.0, 30.0],
                        [29.0, 33.0],
                        [32.0, 36.0],
                        [35.0, 39.0],
                    ],
                    "organic_carbon": [
                        [12.0, 15.0],
                        [9.0, 12.0],
                        [6.0, 9.0],
                        [4.0, 6.0],
                        [3.0, 5.0],
                        [2.0, 4.0],
                    ],
                },
            }
        },
    }


@pytest.fixture
def demo(session, settings, monkeypatch, tmp_path):
    """The demo farm with a seeded parcel whose IGN identity is verified, demo mode on, and both
    the pH and profile snapshots written to a synthetic `data_dir`."""
    farm = ensure_default_farm(session, settings)
    monkeypatch.setattr(settings, "demo_mode", True)
    monkeypatch.setattr(settings, "demo_farm_ids", [farm.id])
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    parcel = make_parcel(session, farm, 1, area="1.5", props={})
    parcel.alias = "P2"
    parcel.iacs_id = IGN_ID
    identity = ExtId(source=IGN_SOURCE, key=IGN_ID, model=Parcel.__tablename__, res_id=parcel.id)
    session.add(identity)
    soilgrids = tmp_path / "soilgrids"
    soilgrids.mkdir()
    (soilgrids / "demo_topsoil_ph.json").write_text(
        json.dumps({IGN_ID: {"min_ph": 6.5, "max_ph": 6.8, "method": "polygon"}})
    )
    profile = soilgrids / "demo_soil_profile.json"
    profile.write_text(json.dumps(_profile_doc()))
    session.commit()
    return SimpleNamespace(farm=farm, parcel=parcel, identity=identity, profile=profile)


@pytest.fixture
def public_demo(demo, settings, session_factory):
    with TestClient(
        create_app(settings, manifests=[FIELDS], session_factory=session_factory)
    ) as app:
        yield app


def test_demo_parcel_panel_shows_profile_alongside_the_ph_estimate(demo, public_demo):
    response = public_demo.get(f"/fields/panel/parcels/{demo.parcel.id}?farm={demo.farm.id}")

    assert response.status_code == 200
    assert "Modelled topsoil pH in water" in response.text
    assert "6.5–6.8" in response.text
    profile = response.text.split("Demo soil profile</span>", 1)[1].split("</details>", 1)[0]
    summary = next(
        m.group(0)
        for m in re.finditer(r"<summary\b[^>]*>(.*?)</summary>", response.text, re.S)
        if "Demo soil profile" in m.group(1)
    )
    assert "list-none" in summary and "group-open:rotate-180" in summary
    details = re.search(r'<details\b[^>]*class="([^"]*)"', response.text).group(1).split()
    assert "group" in details
    for label in (
        "38.0–42.0",
        "100–200 cm",
        "Organic carbon (g/kg)",
        "% by mass",
        "250 m",
        "ISRIC SoilGrids 2.0",
        "CC BY 4.0",
        'scope="row"',
        'scope="col"',
    ):
        assert label in profile
    assert "model cells that intersect" in profile


def test_demo_soil_profile_labels_the_interior_point(demo, public_demo):
    demo.profile.write_text(json.dumps(_profile_doc(method="point")))
    response = public_demo.get(f"/fields/panel/parcels/{demo.parcel.id}")
    profile = response.text.split("Demo soil profile</span>", 1)[1].split("</details>", 1)[0]

    assert response.status_code == 200
    assert "representative point inside the parcel" in profile
    assert "intersect the demo outline" not in profile


@pytest.mark.parametrize("case", ["farm", "exact_ign"])
def test_profile_requires_the_designated_farm_and_exact_seed_alias(
    demo, session, settings, session_factory, monkeypatch, case
):
    if case == "farm":
        other = Farm(name="Other demo farm")
        session.add(other)
        session.flush()
        monkeypatch.setattr(settings, "demo_farm_ids", [other.id])
    else:
        demo.identity.key = "900010"
        session.commit()
    with TestClient(
        create_app(settings, manifests=[FIELDS], session_factory=session_factory),
        headers={"X-Admin-Token": settings.admin_token.get_secret_value()},
    ) as operator:
        response = operator.get(f"/fields/panel/parcels/{demo.parcel.id}")

    assert response.status_code == 200
    assert "Demo soil profile" not in response.text


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "no_parcel",
        "wrong_unit",
        "duplicate_depth",
        "reversed_range",
        "misaligned",
        "numeric_string",
        "nonfinite",
        "carbon_limit",
        "unsafe_url",
    ],
)
def test_invalid_profile_leaves_the_existing_ph_summary(demo, public_demo, case):
    if case == "missing":
        demo.profile.unlink()
    else:
        data = _profile_doc()
        layers = data["parcels"][IGN_ID]["layers"]
        match case:
            case "no_parcel":
                data["parcels"].clear()
            case "wrong_unit":
                data["units"]["sand"] = "g/kg"
            case "duplicate_depth":
                data["depths_cm"][1] = data["depths_cm"][0].copy()
            case "reversed_range":
                layers["ph"][0] = [6.8, 6.5]
            case "misaligned":
                layers["sand"].pop()
            case "numeric_string":
                layers["sand"][0][0] = "38.0"
            case "nonfinite":
                layers["clay"][0][1] = float("nan")
            case "carbon_limit":
                layers["organic_carbon"][0][1] = 1001
            case "unsafe_url":
                data["provenance"]["source_url"] = "javascript:alert(1)"
        demo.profile.write_text(json.dumps(data))
    response = public_demo.get(f"/fields/panel/parcels/{demo.parcel.id}")

    assert response.status_code == 200
    assert "6.5–6.8" in response.text
    assert "Demo soil profile" not in response.text
