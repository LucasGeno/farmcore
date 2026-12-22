"""Historical outline comparisons through the public demo parcel panel."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from farmcore.apps.fields.manifest import MANIFEST as FIELDS
from farmcore.apps.fields.seed import IGN_SOURCE
from farmcore.core.models.canonical import ExtId, Farm, Parcel
from farmcore.core.seed import ensure_default_farm
from farmcore.main import create_app
from tests.apps.operations.conftest import make_parcel

HISTORY = Path("ign") / "demo_parcel_history.json"


def _write(data_dir: Path, parcels: dict) -> None:
    path = data_dir / HISTORY
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"schema_version": 1, "reference_year": 2024, "parcels": parcels}))


def _candidate(id_: str, iou: float, current: float, candidate: float = 1.0) -> dict:
    return {
        "id": id_,
        "iou": iou,
        "current_coverage": current,
        "candidate_coverage": candidate,
    }


@pytest.fixture
def demo(settings, session_factory, session, monkeypatch, tmp_path):
    """A demo parcel with its IGN identity, in demo mode, bound to a temporary `data_dir`."""
    opened = []

    def make(ign_id: str, alias: str) -> tuple:
        farm = ensure_default_farm(session, settings)
        parcel = make_parcel(session, farm, 101, area="1.5", props={"variety": "Merlot"})
        parcel.alias = alias
        parcel.iacs_id = ign_id
        session.add(
            ExtId(
                source=IGN_SOURCE,
                key=ign_id,
                model=Parcel.__tablename__,
                res_id=parcel.id,
            )
        )
        session.commit()
        monkeypatch.setattr(settings, "demo_mode", True)
        monkeypatch.setattr(settings, "demo_farm_ids", [farm.id])
        monkeypatch.setattr(settings, "data_dir", tmp_path)
        client = TestClient(
            create_app(settings, manifests=[FIELDS], session_factory=session_factory)
        )
        opened.append(client)
        return farm, parcel, client

    yield make
    for client in opened:
        client.close()


def _panel(farm, parcel, client) -> str:
    resp = client.get(f"/fields/panel/parcels/{parcel.id}", params={"farm": farm.id})
    assert resp.status_code == 200
    return resp.text


def test_demo_parcel_panel_shows_stable_history_with_attribution(demo, tmp_path):
    """P2 (control): every queried vintage is the same outline, credited to IGN RPG 2.0."""
    farm, parcel, client = demo("900002", "P2")
    _write(
        tmp_path,
        {
            "900002": {
                "2022": [_candidate("900022", 0.999998, 1.0)],
                "2023": [_candidate("900002", 1.0, 1.0)],
            }
        },
    )

    body = _panel(farm, parcel, client)

    assert "<details" in body and "Demo parcel history</span>" in body
    summary = next(
        m.group(0)
        for m in re.finditer(r"<summary\b[^>]*>(.*?)</summary>", body, re.S)
        if "Demo parcel history" in m.group(1)
    )
    assert "list-none" in summary and "group-open:rotate-180" in summary
    details = re.search(r"<details\b[^>]*data-ign-history[^>]*>", body).group(0)
    assert "group" in re.search(r'class="([^"]*)"', details).group(1).split()
    assert "compared with the 2024 demo outline" in body
    assert "2022" in body and "2023" in body
    assert body.count("100% overlap at comparison precision") == 2
    assert "900022" in body  # annual ids change even when the outline does not
    assert "overlap" in body and "covers" in body  # IoU and current coverage, distinctly labelled
    assert "IGN Registre Parcellaire Graphique" in body
    assert "Licence Ouverte 2.0" in body


def test_demo_parcel_panel_shows_a_differing_outline(demo, tmp_path):
    """A single overlapping candidate below near-exact reads as a differing outline."""
    farm, parcel, client = demo("900004", "P4")
    _write(tmp_path, {"900004": {"2023": [_candidate("5000001", 0.877, 0.877)]}})

    body = _panel(farm, parcel, client)

    assert "Different outline" in body
    assert "overlap 87.7%" in body and "covers 87.7% of the 2024 outline" in body


def test_demo_parcel_panel_shows_multiple_candidates_without_asserting_identity(demo, tmp_path):
    """P9's 2023 vintage has two overlapping parcels: shown as candidates, never as a split."""
    farm, parcel, client = demo("900009", "P9")
    _write(
        tmp_path,
        {
            "900009": {
                "2023": [
                    _candidate("900090", 0.5512, 0.5512),
                    _candidate("900091", 0.4488, 0.4488),
                ]
            }
        },
    )

    body = _panel(farm, parcel, client)

    assert "2 candidates overlap the 2024 outline" in body
    assert "900090" in body and "900091" in body
    assert "overlap 55.1%" in body and "overlap 44.9%" in body
    assert "covers 55.1% of the 2024 outline" in body and "covers 44.9% of the 2024 outline" in body
    for forbidden in ("split", "merge", "merged", "became", "renumbered", "same parcel"):
        assert forbidden not in body.lower()


def test_demo_parcel_panel_hides_candidates_below_the_display_threshold(demo, tmp_path):
    """A queried year whose only candidate is below 1% IoU shows none, with the id suppressed."""
    farm, parcel, client = demo("900002", "P2")
    _write(tmp_path, {"900002": {"2023": [_candidate("999", 0.005, 0.005)]}})

    body = _panel(farm, parcel, client)

    assert "Demo parcel history" in body  # the query existed, so the year still appears
    assert "No candidate reached 1% overlap" in body
    assert "999" not in body


def test_malformed_vintage_year_is_rejected_not_a_500(demo, tmp_path):
    """A document with a vintage outside the pinned 2022/2023 set never raises."""
    farm, parcel, client = demo("900002", "P2")
    (tmp_path / HISTORY).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / HISTORY).write_text(
        json.dumps(
            {
                "schema_version": 1,
                "reference_year": 2024,
                "parcels": {"900002": {"19ab": [_candidate("1", 1.0, 1.0)]}},
            }
        )
    )

    body = _panel(farm, parcel, client)

    assert "Demo parcel history" not in body


@pytest.mark.parametrize("missing", ["demo mode", "farm designation", "exact IGN", "snapshot"])
def test_demo_parcel_panel_omits_history_when_unavailable(
    demo, tmp_path, session, settings, monkeypatch, missing
):
    farm, parcel, client = demo("900002", "P2")
    _write(tmp_path, {"900002": {"2023": [_candidate("900002", 1.0, 1.0)]}})
    client.headers["X-Admin-Token"] = settings.admin_token.get_secret_value()
    match missing:
        case "demo mode":
            monkeypatch.setattr(settings, "demo_mode", False)
        case "farm designation":
            other = Farm(name="Other demo farm")
            session.add(other)
            session.flush()
            monkeypatch.setattr(settings, "demo_farm_ids", [other.id])
        case "exact IGN":
            parcel.iacs_id = "900010"
            session.commit()
        case "snapshot":
            (tmp_path / HISTORY).unlink()

    body = _panel(farm, parcel, client)

    assert "Demo parcel history" not in body
