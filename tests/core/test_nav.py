"""The shell's navigation comes from the loaded manifests, grouped Farmer / Apps / Records /
Admin. The phone bottom-nav group (`farmer`) is core-only: core declares its shortcuts, and a
shortcut to a switched-off app is dropped."""

from __future__ import annotations

from pydantic import SecretStr
from starlette.requests import Request

from farmcore import web
from farmcore.core.manifest import Manifest, NavItem
from farmcore.core.nav import active_path, build_nav
from farmcore.main import create_app

TOKEN = "nav-test-token"

FAKES = [
    Manifest(
        name="core",
        version="0.1.0",
        nav=("Home", "/"),
        nav_group="farmer",
        nav_order=10,
        extra_nav=(
            NavItem("Map", "/map/", "farmer", 20, "map"),
            NavItem("Plan", "/plan/", "farmer", 30, "calendar"),
            NavItem("Activity", "/activity/", "farmer", 40, "history"),
        ),
    ),
    Manifest(name="map", version="0.1.0", nav=("Map", "/map/"), nav_group="apps", nav_order=20),
    Manifest(name="plan", version="0.1.0", nav=("Plan", "/plan/"), nav_group="apps", nav_order=30),
    Manifest(
        name="act", version="0.1.0", nav=("Activity", "/activity/"), nav_group="apps", nav_order=40
    ),
    Manifest(
        name="ops",
        version="0.1.0",
        nav=("Diary", "/ops/"),
        nav_group="more",
        nav_order=30,
        extra_nav=(NavItem("Register", "/ops/register", "more", 40),),
    ),
    Manifest(name="kpi", version="0.1.0", nav=("KPIs", "/kpi/"), nav_order=30),
    Manifest(name="st", version="0.1.0", nav=("Stations", "/st/"), nav_order=20),
    Manifest(name="silent", version="0.1.0"),
]


def _labels(items: list[NavItem]) -> list[str]:
    return [i.label for i in items]


def test_core_owns_the_farmer_group_and_extra_nav_keeps_its_group() -> None:
    nav = build_nav(FAKES, is_admin=False)
    assert _labels(nav["farmer"]) == ["Home", "Map", "Plan", "Activity"]
    assert _labels(nav["apps"]) == ["All apps"]
    assert _labels(nav["more"]) == ["Stations", "Diary", "KPIs", "Register"]


def test_core_farmer_shortcut_to_a_switched_off_app_is_dropped() -> None:
    visible = [m for m in FAKES if m.name != "plan"]
    nav = build_nav(visible, is_admin=False)
    assert _labels(nav["farmer"]) == ["Home", "Map", "Activity"]
    assert _labels(nav["apps"]) == ["All apps"]


def test_all_apps_ends_the_apps_group_for_everyone() -> None:
    w = Manifest(name="w", version="0.1.0", nav=("W", "/w/"), nav_group="apps", nav_order=40)
    fakes = [*FAKES, w]
    for admin in (False, True):
        nav = build_nav(fakes, is_admin=admin)
        assert [(i.label, i.path) for i in nav["apps"]] == [
            ("W", "/w/"),
            ("All apps", "/apps"),
        ]
        assert nav["admin"] == []


def test_apps_group_omits_a_page_already_in_the_farmer_group() -> None:
    core = Manifest(
        name="core",
        version="0.1.0",
        extra_nav=(NavItem("Map", "/fields/", "farmer", 20, "map"),),
    )
    fields = Manifest(
        name="fields", version="0.1.0", nav=("Map", "/fields/"), nav_group="apps", nav_order=20
    )
    nav = build_nav([core, fields], is_admin=False)
    assert [(i.label, i.path) for i in nav["farmer"]] == [("Map", "/fields/")]
    assert [(i.label, i.path) for i in nav["apps"]] == [("All apps", "/apps")]
    assert [i.path for items in nav.values() for i in items].count("/fields/") == 1


def test_admin_items_only_for_admins() -> None:
    admin_only = Manifest(name="x", version="0.1.0", nav=("X", "/x/"), nav_group="admin")
    assert build_nav([admin_only], is_admin=False)["admin"] == []
    assert _labels(build_nav([admin_only], is_admin=True)["admin"]) == ["X"]


def test_ties_keep_load_order() -> None:
    a = Manifest(name="a", version="0.1.0", nav=("A", "/a/"))
    b = Manifest(name="b", version="0.1.0", nav=("B", "/b/"))
    assert _labels(build_nav([b, a], is_admin=False)["more"]) == ["B", "A"]


def test_active_path_is_the_longest_matching_prefix() -> None:
    items = build_nav(FAKES, is_admin=False)["more"]
    assert active_path(items, "/ops/register") == "/ops/register"
    assert active_path(items, "/ops/parcels/3") == "/ops/"
    assert active_path(items, "/elsewhere") is None


def _app(settings, session_factory):
    return _demo_app(settings, session_factory)[0]


def _demo_app(settings, session_factory):
    from farmcore.core.seed import ensure_default_farm

    with session_factory() as session:
        farm = ensure_default_farm(session, settings)
        farm_id = farm.id
        session.commit()
    app = create_app(
        settings.model_copy(
            update={"admin_token": SecretStr(TOKEN), "demo_mode": True, "demo_farm_ids": [farm_id]}
        ),
        session_factory=session_factory,
    )
    return app, farm_id


def _page(
    app,
    path: str,
    *,
    admin: bool = False,
    role: str | None = None,
    farm_id: int | None = None,
) -> str:
    headers = [(b"x-admin-token", TOKEN.encode())] if admin else []
    request = Request(
        {"type": "http", "method": "GET", "path": path, "headers": headers, "app": app}
    )
    if role is not None:
        from farmcore.core.identity import Principal

        request.state.principal = Principal(1, "farmer", "session", "csrf", {farm_id: role})
        request.state.selected_farm_id = farm_id
    return web.render(request, "core/base.html").body.decode()


def test_shell_renders_bottom_nav_more_and_hides_admin(settings, session_factory) -> None:
    app = _app(settings, session_factory)
    html = _page(app, "/fields/")
    assert '<nav id="navbar"' in html
    bottom = html.split('id="bottom-nav"', 1)[1].split("</nav>", 1)[0]
    for label in ("Home", "Map", "Plan", "Activity"):
        assert label in bottom
    assert "Weather" not in bottom
    more = html.split('id="more-menu"', 1)[1].split("</dialog>", 1)[0]
    apps, expert = more.split("Records", 1)
    for label in ("Crop protection", "Weather", "Season &amp; impact"):
        assert label in apps
    # A demo visitor cannot open the owner-only or member-only pages.
    for label in ("Sharing", "Planned jobs"):
        assert label not in apps
    assert "Diary" in expert
    for label in ("AI log", "Parameter review", "Recommendation review"):
        assert label not in expert
    side = html.split('id="nav-apps"', 1)[1].split("</div>", 1)[0]
    assert "Crop protection" in side and "Diary" not in side
    assert 'href="/apps"' in side  # everyone can see the Apps page
    assert 'href="/apps"' in apps


def test_current_page_is_marked(settings, session_factory) -> None:
    html = _page(_app(settings, session_factory), "/operations/register")
    assert 'href="/operations/register" aria-current="page"' in html
    assert 'href="/operations/" aria-current="page"' not in html


def test_anonymous_demo_sidebar_hides_member_and_owner_links(settings, session_factory) -> None:
    html = _page(_app(settings, session_factory), "/today/")
    for path in (
        "/planning/",
        "/review/",
        "/share/",
        "/chat/",
        "/onboarding/",
        "/onboarding/import",
        "/onboarding/crops",
        "/onboarding/bundles",
    ):
        assert f'href="{path}"' not in html


def test_member_sidebar_keeps_member_links_and_hides_owner_and_admin_links(
    settings, session_factory
) -> None:
    app, farm_id = _demo_app(settings, session_factory)
    html = _page(app, "/today/", role="advisor", farm_id=farm_id)
    for path in ("/planning/", "/review/", "/review/recommendations/"):
        assert f'href="{path}"' in html
    for path in (
        "/share/",
        "/chat/",
        "/onboarding/",
        "/onboarding/import",
        "/onboarding/crops",
        "/onboarding/bundles",
    ):
        assert f'href="{path}"' not in html


def test_owner_sidebar_also_keeps_sharing(settings, session_factory) -> None:
    app, farm_id = _demo_app(settings, session_factory)
    html = _page(app, "/today/", role="owner", farm_id=farm_id)
    for path in (
        "/planning/",
        "/review/",
        "/share/",
        "/onboarding/",
        "/onboarding/import",
        "/onboarding/crops",
        "/onboarding/bundles",
    ):
        assert f'href="{path}"' in html
    assert 'href="/chat/"' not in html


def test_admin_sidebar_keeps_everything(settings, session_factory) -> None:
    app, _ = _demo_app(settings, session_factory)
    html = _page(app, "/today/", admin=True)
    for path in (
        "/planning/",
        "/review/",
        "/share/",
        "/chat/",
        "/onboarding/",
        "/onboarding/import",
        "/onboarding/crops",
        "/onboarding/bundles",
    ):
        assert f'href="{path}"' in html


def test_anonymous_apps_page_hides_member_only_tile_links(settings, session_factory) -> None:
    from fastapi.testclient import TestClient

    app, _ = _demo_app(settings, session_factory)
    with TestClient(app) as c:
        page = c.get("/apps").text
    assert "/review/recommendations/" not in page
    assert 'href="/review/"' not in page


def test_admin_apps_page_keeps_member_only_tile_links(settings, session_factory) -> None:
    from fastapi.testclient import TestClient

    app, _ = _demo_app(settings, session_factory)
    with TestClient(app, headers={"X-Admin-Token": TOKEN}) as c:
        page = c.get("/apps").text
    assert "/review/recommendations/" in page
    assert 'href="/review/"' in page


def test_a_member_of_another_farm_gets_no_member_links_here(settings, session_factory) -> None:
    from farmcore.core.identity import Principal

    app, farm_id = _demo_app(settings, session_factory)
    request = Request(
        {"type": "http", "method": "GET", "path": "/today/", "headers": [], "app": app}
    )
    request.state.principal = Principal(1, "farmer", "session", "csrf", {farm_id + 1: "owner"})
    request.state.selected_farm_id = farm_id
    html = web.render(request, "core/base.html").body.decode()
    for path in ("/planning/", "/review/", "/share/"):
        assert f'href="{path}"' not in html
