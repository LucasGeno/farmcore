"""R3-01: a section says its shared product and window once, not once per row.

Non-experts see no priority-why on the rows (the Today home already hides it from them);
experts still do. A row restates its product or "Next window" line only when the rows in its
section differ, and a section whose hero already states the shared product/window adds no
header line."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

import pytest

from farmcore.apps.advisor.advice import Advice
from farmcore.core.clock import set_replay
from farmcore.core.seed import ensure_default_farm
from tests.apps.advisor import scenes
from tests.apps.advisor.review_fixtures import complete_station
from tests.apps.operations.conftest import make_parcel

manifests, seeded, step = scenes.manifests, scenes.seeded, scenes.step

NOW = datetime(2024, 4, 10, 6, tzinfo=UTC)


def _section(page: str, decision: str) -> str:
    """The markup of one by-decision section, up to the next section or the section list end."""
    start = page.index(f'id="section-{decision}"')
    ends = [
        i for i in (page.find('id="section-', start + 1), page.find("</section>", start)) if i > 0
    ]
    return page[start : min(ends)]


def _rows(page: str, decision: str) -> list[str]:
    """Each by-decision row's markup, in list order."""
    return re.findall(
        r'<li\b[^>]*\bdata-home-parcel="[^"]+"[^>]*>(.*?)</li>', _section(page, decision), re.S
    )


# --- Demo (data) scenarios -------------------------------------------------


@pytest.mark.data
def test_by_decision_rows_drop_repeated_product_window_and_why(client, seeded, step) -> None:
    seeded("B")
    step("2024-04-10 06:00")

    page = client.get("/advisor/").text
    rows = _rows(page, "spray")

    assert len(rows) == 10
    for row in rows:
        assert "copper" not in row
        assert "Next window" not in row and "data-next-window" not in row
        assert "Unprotected 30 h" not in row and "data-priority-why" not in row
    # The hero still states the product and the window once.
    assert "with copper" in page
    assert "spray window open now" in page


@pytest.mark.data
def test_expert_rows_still_show_the_priority_why(client, seeded, step) -> None:
    seeded("B")
    step("2024-04-10 06:00")
    client.cookies.set("expert", "1")

    page = client.get("/advisor/").text
    rows = _rows(page, "spray")

    assert len(rows) == 10
    for row in rows:
        assert "data-priority-why" in row and "Unprotected 30 h" in row
    # The per-model details stay.
    assert "<details" in _section(page, "spray")


# --- Synthetic (fast) scenarios --------------------------------------------


@pytest.fixture
def farm_parcels(session, settings):
    """The default farm, a complete station and three synthetic parcels, clock at `NOW`."""
    farm = ensure_default_farm(session, settings)
    complete_station(session, farm.id, NOW)
    parcels = [
        make_parcel(session, farm, 1, area="1.0", props={"variety": "Merlot"}),
        make_parcel(session, farm, 2, area="1.0", props={"variety": "Merlot"}),
        make_parcel(session, farm, 3, area="1.0", props={"variety": "Merlot"}),
    ]
    set_replay(session, NOW, settings)
    session.commit()
    return farm, parcels


def advice(farm, parcel, decision="spray", products=("copper",), window=None) -> Advice:
    return Advice(
        farm_id=farm.id,
        parcel_id=parcel.id,
        evaluated_at=NOW,
        decision=decision,
        next_window_start=window,
        next_window_end=None,
        products=[{"name": p} for p in products],
        props={"headline": "Synthetic stored advice"},
        reasons=[],
    )


def test_spray_rows_with_different_windows_keep_each_window(client, session, farm_parcels) -> None:
    farm, parcels = farm_parcels
    session.add(advice(farm, parcels[0], window=NOW))
    session.add(advice(farm, parcels[1], window=NOW + timedelta(hours=2)))
    session.commit()

    rows = _rows(client.get("/advisor/", params={"farm": farm.id}).text, "spray")

    assert len(rows) == 2
    for row in rows:
        assert "data-next-window" in row


def test_spray_rows_with_different_products_keep_each_product(
    client, session, farm_parcels
) -> None:
    farm, parcels = farm_parcels
    session.add(advice(farm, parcels[0], products=("copper",)))
    session.add(advice(farm, parcels[1], products=("sulphur",)))
    session.commit()

    rows = _rows(client.get("/advisor/", params={"farm": farm.id}).text, "spray")

    assert len(rows) == 2
    assert "copper" in rows[0] and "sulphur" not in rows[0]
    assert "sulphur" in rows[1] and "copper" not in rows[1]


def test_a_non_lead_section_states_its_shared_product_and_window_once(
    client, session, farm_parcels
) -> None:
    farm, parcels = farm_parcels
    window = NOW + timedelta(hours=4)
    session.add(advice(farm, parcels[0], decision="spray", window=NOW))
    session.add(advice(farm, parcels[1], decision="wait", products=("sulphur",), window=window))
    session.add(advice(farm, parcels[2], decision="wait", products=("sulphur",), window=window))
    session.commit()

    page = client.get("/advisor/", params={"farm": farm.id}).text
    section = _section(page, "wait")

    # The hero is about the spray lead; the wait section's shared product and window move to
    # its header line, and the rows stop repeating them.
    assert "sulphur" in section and "Next window" in section
    rows = _rows(page, "wait")
    assert len(rows) == 2
    for row in rows:
        assert "sulphur" not in row and "data-next-window" not in row
