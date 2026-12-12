"""Ticket 05 — per-parcel advice page layout.

The config-version line ("Parameter version … · …") is reviewer language, so it moves out of the
headline card into the "Details" disclosure; the "Season history" section lines up with the card
column above it (same ``mx-auto max-w-3xl`` width). The unavailable page keeps both sections
full width, so they already line up there.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from farmcore.apps.advisor.advice import Advice
from farmcore.core.clock import set_replay
from farmcore.core.seed import ensure_default_farm
from tests.apps.advisor.review_fixtures import complete_station
from tests.apps.operations.conftest import make_parcel

NOW = datetime(2024, 5, 10, 4, tzinfo=UTC)


@pytest.fixture
def parcel_page(session, settings):
    """A default farm with one advised parcel and a complete station, so the canonical card
    renders (not the unavailable view) with a stored current advice row."""
    farm = ensure_default_farm(session, settings)
    complete_station(session, farm.id, NOW)
    parcel = make_parcel(session, farm, 301, area="1.5", props={"variety": "Merlot"})
    session.add(
        Advice(
            farm_id=farm.id,
            parcel_id=parcel.id,
            evaluated_at=NOW,
            decision="wait",
            props={"headline": "Synthetic stored current advice"},
            reasons=[
                {
                    "rule": "season_gate",
                    "verdict": "active",
                    "inputs": {},
                    "threshold": {"season_gate": "2024-04-01"},
                    "source": "Synthetic source",
                }
            ],
        )
    )
    set_replay(session, NOW, settings)
    session.commit()
    return farm, parcel


def _headline_region(page: str) -> str:
    """Everything before the Details disclosure: the headline card and the other cards."""
    return page.split('<details id="why"', 1)[0]


def _details_body(page: str) -> str:
    return page.split('<details id="why"', 1)[1].split("</details>", 1)[0]


def test_config_version_line_sits_in_the_details_disclosure_not_the_headline(client, parcel_page):
    farm, parcel = parcel_page

    page = client.get(f"/advisor/parcels/{parcel.id}", params={"farm": farm.id}).text

    # Exactly one, and it is inside the Details disclosure, not the headline card.
    assert page.count("data-config-version") == 1
    assert "data-config-version" in _details_body(page)
    assert "data-config-version" not in _headline_region(page)
    # The legacy branch keeps its wording.
    assert "Legacy · unversioned parameters" in _details_body(page)


def test_versioned_config_line_keeps_its_wording_inside_the_details_disclosure(
    client, parcel_page, session
):
    farm, parcel = parcel_page
    advice = session.scalar(select(Advice).where(Advice.parcel_id == parcel.id))
    advice.props = {
        "headline": "Synthetic stored current advice",
        "config_version": {"id": 7, "status": "reviewed"},
    }
    session.commit()

    page = client.get(f"/advisor/parcels/{parcel.id}", params={"farm": farm.id}).text

    assert "Parameter version 7 · reviewed." in _details_body(page)
    assert "Human opinion is not proof of field accuracy." in _details_body(page)
    assert "data-config-version" not in _headline_region(page)


def test_season_history_column_matches_the_card_wrapper_width(client, parcel_page):
    farm, parcel = parcel_page

    page = client.get(f"/advisor/parcels/{parcel.id}", params={"farm": farm.id}).text

    wrapper = re.search(r'<div class="([^"]*fc-card[^"]*)"', page)
    assert wrapper is not None
    assert {"mx-auto", "max-w-3xl"} <= set(wrapper.group(1).split())

    section = re.search(r'<section aria-labelledby="history-heading"[^>]*class="([^"]*)"', page)
    assert section is not None
    assert {"mx-auto", "max-w-3xl"} <= set(section.group(1).split())


def test_unavailable_history_lines_up_with_the_full_width_notice(client, parcel_page, session):
    # The unavailable notice is not inside the narrow card wrapper, so its history stays full
    # width too; narrowing only the history would misalign the two.
    farm, parcel = parcel_page
    farm.props = {"advisor_unavailable_reason": "Synthetic verified catalogue unavailable"}
    session.commit()

    page = client.get(f"/advisor/parcels/{parcel.id}", params={"farm": farm.id}).text

    section = re.search(r'<section aria-labelledby="history-heading"[^>]*class="([^"]*)"', page)
    assert section is not None
    assert "max-w-3xl" not in section.group(1).split()
    assert "data-advice-unavailable" in page
