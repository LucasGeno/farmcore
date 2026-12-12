"""R2-02: say the action and the validation once per parcel list, not once per row.

A list whose hero or group header already states an action drops that action's chip from its
rows; a row with a different action keeps its chip. The validation badge moves from the rows to
the group header (one per list) when every row shares the same model-validation level, which it
always does in the lists (the level comes from the loaded models, not the row)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from farmcore.apps.advisor.advice import Advice
from farmcore.core.clock import set_replay
from farmcore.core.seed import ensure_default_farm
from tests.apps.advisor.review_fixtures import complete_station
from tests.apps.operations.conftest import make_parcel

NOW = datetime(2024, 5, 10, 4, tzinfo=UTC)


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


def advice(farm, parcel, decision):
    return Advice(
        farm_id=farm.id,
        parcel_id=parcel.id,
        evaluated_at=NOW,
        decision=decision,
        props={"headline": "Synthetic stored advice"},
        reasons=[],
    )


def _section(page: str, decision: str) -> str:
    """The markup of one by-decision section, up to the next section or the section list end."""
    start = page.index(f'id="section-{decision}"')
    next_section = page.find('id="section-', start + 1)
    end = next_section if next_section > 0 else page.index("</section>", start)
    return page[start:end]


def test_crop_protection_section_says_action_and_validation_once(client, session, farm_parcels):
    farm, parcels = farm_parcels
    for p in parcels:
        session.add(advice(farm, p, "spray"))
    session.commit()

    body = client.get("/advisor/", params={"farm": farm.id}).text
    section = _section(body, "spray")

    # The group header carries the action word and exactly one validation badge.
    header = section.split("</h2>", 1)[0]
    assert "Spray" in header
    assert header.count('data-validation="unvalidated"') == 1
    # The rows carry no action chip and no validation badge.
    assert "data-decision=" not in section
    assert section.count("data-validation=") == 1


def test_home_attention_rows_restate_nothing_the_hero_says(client, session, farm_parcels):
    farm, parcels = farm_parcels
    for p in parcels:
        session.add(advice(farm, p, "spray"))
    session.commit()

    body = client.get("/advisor/today", params={"farm": farm.id, "view": "attention"}).text

    # The hero states "spray" once and shows one validation badge; the three rows add none.
    assert body.count('data-decision="spray"') == 1
    assert body.count("data-validation=") == 1


def test_home_attention_keeps_a_different_actions_badge(client, session, farm_parcels):
    farm, parcels = farm_parcels
    for p, decision in zip(parcels, ("spray", "spray", "wait"), strict=True):
        session.add(advice(farm, p, decision))
    session.commit()

    body = client.get("/advisor/today", params={"farm": farm.id, "view": "attention"}).text

    # The hero says "spray": the spray rows drop their chip, the wait row keeps its "Wait" chip.
    assert body.count('data-decision="spray"') == 1
    assert body.count('data-decision="wait"') == 1


def test_today_full_group_header_carries_the_validation_badge(client, session, farm_parcels):
    farm, parcels = farm_parcels
    for p in parcels:
        session.add(advice(farm, p, "spray"))
    session.commit()

    body = client.get("/advisor/today", params={"farm": farm.id}).text

    # The "Needs a spray" group header holds the one validation badge for its rows.
    header = body.split("Needs a spray", 1)[1].split("</h3>", 1)[0]
    assert header.count("data-validation=") == 1
    # Only the hero and that one group header carry a badge: the rows add none.
    assert body.count("data-validation=") == 2


def test_a_limited_assessment_keeps_its_qualified_chip(client, session, farm_parcels):
    farm, parcels = farm_parcels
    for i, p in enumerate(parcels):
        row = advice(farm, p, "spray")
        if i == 0:
            row.props = {**row.props, "assessment_status": "limited"}
        session.add(row)
    session.commit()

    section = _section(client.get("/advisor/", params={"farm": farm.id}).text, "spray")

    # "Spray · assessment limited" says more than the header: it stays, on that row only.
    assert section.count("assessment limited") == 1
    assert section.count('data-decision="spray"') == 1
