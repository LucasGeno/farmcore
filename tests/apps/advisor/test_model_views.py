"""Model tabs show scoped, stored disease facts without changing advice or exports."""

import html
import re
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import func, select

from farmcore.apps.advisor.advice import Advice
from farmcore.core.models.canonical import Farm
from tests.apps.advisor import scenes
from tests.apps.advisor.test_card_plain import parcel_id

manifests, seeded, step = scenes.manifests, scenes.seeded, scenes.step


def _model_section(page: str) -> str:
    start = page.index('aria-label="Parcels by model"')
    return page[start : page.index("</section>", start)]


def _model_rows(page: str) -> dict[str, str]:
    """Each model row's markup by alias (the alias/name/link list, not the expert table)."""
    return dict(
        re.findall(
            r'<li\b[^>]*\bdata-home-parcel="([^"]+)"[^>]*>(.*?)</li>', _model_section(page), re.S
        )
    )


@pytest.mark.data
def test_model_switcher_shows_actual_april_driver_and_keeps_farm(client, session, seeded, step):
    seeded()
    step("2024-04-10 06:00")
    farm_id = session.scalar(select(Farm.id).order_by(Farm.id))
    before = session.scalar(select(func.count()).select_from(Advice))
    downy = html.unescape(client.get("/advisor/", params={"model": "downy", "farm": farm_id}).text)
    assert 'aria-label="Crop protection models"' in downy
    assert f"/advisor/?model=powdery&farm={farm_id}" in downy
    assert 'data-model="downy"' in downy and 'data-model="powdery"' not in downy
    assert "Spray copper" in downy
    # The stored rule id sits behind "Rules and sources", which is Expert-only.
    assert "downy_3_10" not in downy
    powdery = client.get("/advisor/?model=powdery").text
    assert "outside powdery period" in powdery and "No powdery pass due" in powdery
    assert "Spray copper" not in powdery
    assert "Gubler" not in powdery  # rule id, Expert-only
    # Disabled (not modelled) models are not listed at all: no dead button, no "Insects".
    assert "disabled" not in powdery and "Insects (not modelled yet)" not in powdery
    client.cookies.set("expert", "1")
    assert "downy_3_10" in html.unescape(
        client.get("/advisor/", params={"model": "downy", "farm": farm_id}).text
    )
    assert "Gubler" in client.get("/advisor/?model=powdery").text
    client.cookies.clear()
    assert session.scalar(select(func.count()).select_from(Advice)) == before


@pytest.mark.spanish_data
@pytest.mark.parametrize("model", ["all", "downy", "powdery"])
@pytest.mark.data
def test_models_withhold_spain_and_preserve_switcher(client, session, seeded, model):
    seeded("B")
    es = session.scalar(select(Farm).where(Farm.props["country"].astext == "ES"))
    page = html.unescape(client.get("/advisor/", params={"farm": es.id, "model": model}).text)
    assert 'aria-label="Crop protection models"' in page
    assert "Crop protection unavailable" in page and "InfoRiego" in page
    assert "Les Granges" not in page and "Spray copper" not in page
    assert 'data-model="downy"' not in page and 'data-model="powdery"' not in page


def test_unmodelled_insects_cannot_be_selected(client, session, settings):
    from farmcore.core.seed import ensure_default_farm

    ensure_default_farm(session, settings)
    session.commit()
    assert client.get("/advisor/?model=insects").status_code == 422


def test_models_nav_has_no_disabled_button(client, session, settings):
    from farmcore.core.seed import ensure_default_farm

    ensure_default_farm(session, settings)
    session.commit()
    page = client.get("/advisor/").text
    nav = page[page.index('aria-label="Crop protection models"') : page.index("</nav>")]
    assert "<button" not in nav and "disabled" not in nav and "Insects" not in nav


@pytest.mark.data
def test_all_risks_keeps_aggregate_and_missing_reasons_are_not_safe(client, seeded):
    seeded()
    client.cookies.set("expert", "1")  # model checklists are Expert only (N4)
    page = client.get("/advisor/").text
    assert 'id="farm-summary"' in page
    assert page.count('data-home-parcel="') == 10
    assert "Not evaluated" in page
    assert "No downy pass due" not in page


@pytest.mark.data
def test_model_tab_is_one_list_of_parcel_links_without_expert_chrome(client, session, seeded, step):
    seeded()
    step("2024-04-10 06:00")
    downy = html.unescape(client.get("/advisor/?model=downy").text)
    assert "Open combined protection" not in downy
    assert "Rules and sources" not in downy
    # The row heading shows the status only, not "Downy mildew · …" (the tab already says that).
    assert "Downy mildew ·" not in downy
    rows = _model_rows(downy)
    assert sorted(rows) == sorted(f"P{n}" for n in range(1, 11))
    for alias, markup in rows.items():
        links = re.findall(r'<a\b[^>]*\bhref="([^"]+)"', markup)
        assert len(links) == 1, f"{alias} is a single link"
        assert "<details" not in markup, f"{alias} has no <details> (so none nested in the link)"
        destination = urlsplit(html.unescape(links[0]))
        assert destination.path == f"/fields/parcels/{parcel_id(session, alias)}"
        assert parse_qs(destination.query)["view"] == ["protection"]


@pytest.mark.data
def test_powdery_tab_shows_status_only_too(client, seeded, step):
    seeded()
    step("2024-04-10 06:00")
    powdery = html.unescape(client.get("/advisor/?model=powdery").text)
    assert "Powdery mildew ·" not in powdery
    assert "Open combined protection" not in powdery


@pytest.mark.data
def test_expert_model_tab_keeps_rules_and_sources_outside_the_link(client, seeded, step):
    seeded()
    step("2024-04-10 06:00")
    client.cookies.set("expert", "1")
    downy = html.unescape(client.get("/advisor/?model=downy").text)
    assert "Rules and sources" in downy
    assert "Open combined protection" not in downy
    rows = _model_rows(downy)
    assert len(rows) == 10
    for alias, markup in rows.items():
        link = re.search(r"<a\b[^>]*>(.*?)</a>", markup, re.S)
        assert link is not None and "<details" not in link.group(1), (
            f"{alias} link has no <details>"
        )
        assert "<details" in markup, f"{alias} still reaches Rules and sources"


@pytest.mark.data
def test_all_risks_expert_details_keep_model_labels(client, seeded, step):
    seeded()
    step("2024-04-10 06:00")
    client.cookies.set("expert", "1")
    page = html.unescape(client.get("/advisor/").text)
    assert "Downy mildew · risk" in page
    assert "Powdery mildew · outside powdery period" in page


@pytest.mark.data
def test_tour_can_read_models_and_app_off_removes_entry(client, seeded, step):
    seeded()
    step("2024-04-10 06:00")
    client.cookies.set("farmcore_tour", "1")
    page = client.get("/advisor/?model=downy").text
    assert "Spray copper" in page and "Log a spray" not in page
    assert "https://t.me/" not in page
    client.cookies.clear()
    for name in ("kpi", "chat", "planning", "forecast", "review", "advisor"):
        assert client.post(f"/apps/{name}/uninstall").status_code == 200
    home = client.get("/today/").text
    assert 'hx-get="/advisor/today' not in home


@pytest.mark.data
def test_filtered_model_keeps_its_stored_actions_before_protected_parcels(
    client, session, seeded, step
):
    import re

    from farmcore.apps.advisor.demo import apply_live_loop

    seeded("B")
    farm = session.scalar(select(Farm).order_by(Farm.id))
    apply_live_loop(session, farm, scenes.local("2024-04-10 06:00"))
    session.commit()
    step("2024-04-10 06:00")
    downy = client.get("/advisor/?model=downy").text
    powdery = client.get("/advisor/?model=powdery").text

    def aliases(page):
        return re.findall(r'data-home-parcel="([^"]+)"', page)

    assert aliases(downy)[:3] == ["P5", "P6", "P7"]
    assert aliases(powdery)[:3] == ["P1", "P2", "P3"]
