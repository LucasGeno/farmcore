"""Shared Jinja templates: `core/templates` plus every `apps/*/templates` folder.

Template names are namespaced by folder: `core/base.html`, `fields/map.html`, ...
"""

from __future__ import annotations

import secrets
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import Request
from fastapi.templating import Jinja2Templates
from jinja2 import ChoiceLoader, FileSystemLoader, pass_context
from jinja2.runtime import Context
from starlette.responses import HTMLResponse

from farmcore.core.model_spec import VALIDATION_LEVELS, KindValidation, kind_validation
from farmcore.core.nav import active_path, build_nav
from farmcore.core.navigation import map_read_url as _map_read_url
from farmcore.core.navigation import resolved_url
from farmcore.core.registry import visible_manifests
from farmcore.core.tour import is_tour
from farmcore.core.urls import with_farm
from farmcore.settings import Settings

PACKAGE_DIR = Path(__file__).resolve().parent
LOCAL_FORMAT = "%d %b %Y %H:%M"


def template_dirs() -> list[Path]:
    dirs = [PACKAGE_DIR / "core" / "templates"]
    dirs += sorted(p for p in (PACKAGE_DIR / "apps").glob("*/templates") if p.is_dir())
    return dirs


def _display_tz(context: Context) -> str:
    # A page rendering one farm's data passes that farm's zone as `farm_tz`.
    farm_tz = context.get("farm_tz")
    if isinstance(farm_tz, str) and farm_tz:
        return farm_tz
    request = context.get("request")
    settings = getattr(getattr(request, "app", None), "state", None)
    settings = getattr(settings, "settings", None)
    if isinstance(settings, Settings):
        return settings.display_tz
    return Settings.model_fields["display_tz"].default


@pass_context
def local(context: Context, value: datetime | None) -> str:
    """UTC datetime -> display timezone, `10 Apr 2024 06:00`. Naive values are taken as UTC."""
    if value is None:
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(ZoneInfo(_display_tz(context))).strftime(LOCAL_FORMAT)


def explicit_farm(request: Request | None) -> int | None:
    """A resolved explicit selection, or an untrusted selector that endpoints must authorize."""
    if (
        request is None
        or not request.scope.get("query_string")
        or "farm" not in request.query_params
    ):
        return None
    selected = getattr(request.state, "selected_farm_id", request.query_params.get("farm"))
    try:
        farm_id = int(selected)
    except (TypeError, ValueError):
        return None
    return farm_id if farm_id > 0 else None


def context_url(request: Request | None, path: str) -> str:
    """Keep explicit farm context without changing global cookies or granting access."""
    farm_id = explicit_farm(request)
    return with_farm(path, farm_id) if farm_id is not None else path


@pass_context
def farm_url(context: Context, path: str) -> str:
    return context_url(context.get("request"), path)


@pass_context
def map_read_url(context: Context, path: str, parcel_id: int) -> str:
    return _map_read_url(context.get("request"), path, parcel_id)


@pass_context
def resolved_farm_url(context: Context, path: str) -> str:
    return resolved_url(context.get("request"), path)


@pass_context
def model_validation(context: Context, kind: str) -> KindValidation | None:
    """The validation a result of assessment `kind` shows (`core/_validation.html`)."""
    manifests = context.get("manifests")
    if manifests is None:
        request = context.get("request")
        manifests = getattr(getattr(getattr(request, "app", None), "state", None), "manifests", ())
    return kind_validation(manifests, kind)


def validation_label(level: str) -> str:
    """The display label for a validation level key, falling back to the key itself.

    The badge derives its words from the level rather than a stored `label`, so a result stamped
    before a label changed still shows the current wording.
    """
    return VALIDATION_LEVELS.get(level, level)


templates = Jinja2Templates(directory=template_dirs()[0])
templates.env.loader = ChoiceLoader([FileSystemLoader(d) for d in template_dirs()])
templates.env.filters["local"] = local
templates.env.globals["farm_url"] = farm_url
templates.env.globals["map_read_url"] = map_read_url
templates.env.globals["resolved_farm_url"] = resolved_farm_url
templates.env.globals["model_validation"] = model_validation
templates.env.globals["validation_label"] = validation_label


def operator_authenticated(request: Request) -> bool:
    """Operator credential authority, independent of the read-only tour preference."""
    settings = getattr(request.app.state, "settings", None)
    if not isinstance(settings, Settings):
        return False
    token = settings.admin_token
    if token is None or not token.get_secret_value():
        return False
    given = request.headers.get("X-Admin-Token") or request.cookies.get("admin_token") or ""
    return secrets.compare_digest(given.encode(), token.get_secret_value().encode())


def is_admin(request: Request) -> bool:
    """Operator actions/UI are disabled in tour mode; farm reads retain credential authority."""
    return not is_tour(request) and operator_authenticated(request)


EXPERT_COOKIE = "expert"
SUNLIGHT_COOKIE = "sunlight"


def is_expert(request: Request) -> bool:
    """The viewer's "Expert view" preference (a plain cookie, not a permission)."""
    return request.cookies.get(EXPERT_COOKIE) == "1"


def is_sunlight(request: Request) -> bool:
    """The viewer's Sunlight (high-contrast) preference: a plain cookie, like Expert."""
    return request.cookies.get(SUNLIGHT_COOKIE) == "1"


def app_is_on(request: Request, name: str) -> bool:
    """App `name` is loaded and switched on for this request (`visible_manifests`)."""
    return any(m.name == name for m in visible_manifests(request))


def render_needs_app(
    request: Request, capability: str, needs: str, needs_title: str, *, page: bool = False
) -> HTMLResponse:
    """`capability` cannot be offered because app `needs` (`needs_title` to the farmer) is not
    on: a fragment, or a whole page, that says so instead of an empty or all-clear answer."""
    return render(
        request,
        "core/needs_app.html" if page else "core/_needs_app.html",
        capability=capability,
        needs_app=needs,
        needs_title=needs_title,
    )


_NAV_LEVEL = {"any": 0, "member": 1, "owner": 2}


def _nav_level(principal, farm_id: int | None, operator: bool) -> int:
    """The viewer's access level (0..2) for nav gating: the installation operator or a farm
    owner = 2, an active member of the selected farm = 1, anyone else (the anonymous demo
    visitor, or a member of another farm only) = 0."""
    if operator:
        return 2
    if principal is None:
        return 0
    role = principal.memberships.get(farm_id)
    if role == "owner":
        return 2
    return 1 if role else 0


def nav_access_level(request: Request) -> int:
    """The highest nav_access level the current viewer may open (0..2): for the shell nav and the
    Apps page tiles. `is_admin` callers still skip filtering so admin-only links survive."""
    from farmcore.core.identity import principal_for

    return _nav_level(
        principal_for(request),
        getattr(request.state, "selected_farm_id", None),
        operator_authenticated(request),
    )


def nav_link_openable(path: str, access: str, level: int, *, admin: bool) -> bool:
    """Whether a nav link (a sidebar entry or an Apps tile) renders for this viewer."""
    if admin:
        return True
    if path.rstrip("/") == "/chat":  # the operator's audit page is admin-only
        return False
    return _NAV_LEVEL[access] <= level


def _nav_visible(item, principal, level: int) -> bool:
    """Whether a sidebar `item` renders for this viewer. A signed-in member's browser is refused
    `/apps` at the HTTP boundary (privacy.py), so that link hides for members but not for the
    anonymous demo visitor, who may open the grid read-only."""
    if principal is not None and item.path.rstrip("/") == "/apps":
        return False
    return nav_link_openable(item.path, item.access, level, admin=False)


def render(request: Request, name: str, **ctx: Any) -> HTMLResponse:
    """Render a template with the shell context: `manifests` (the visible apps: loaded and not
    switched off), `is_admin`, `expert`, and the grouped `nav` with the item matching the current
    path (`nav_current`)."""
    from farmcore.core.identity import principal_for

    principal = principal_for(request)
    farm_id = getattr(request.state, "selected_farm_id", None)
    manifests = visible_manifests(request)
    admin = is_admin(request)
    nav = build_nav(manifests, is_admin=admin)
    if not admin:
        level = _nav_level(principal, farm_id, operator_authenticated(request))
        nav = {
            group: [item for item in items if _nav_visible(item, principal, level)]
            for group, items in nav.items()
        }
    path = request.url.path
    base = {
        "principal_login": principal.login if principal else None,
        "member_role": principal.memberships.get(farm_id) if principal else None,
        "is_farm_owner": admin or bool(principal and principal.memberships.get(farm_id) == "owner"),
        "csrf_token": request.cookies.get("farmcore_csrf", "") if principal else "",
        "manifests": manifests,
        "is_admin": admin,
        "is_tour": is_tour(request),
        "expert": is_expert(request),
        "sunlight": is_sunlight(request),
        "farm_query": explicit_farm(request),
        "nav": nav,
        "nav_current": active_path([i for group in nav.values() for i in group], path),
        "nav_request_path": path + (f"?{request.url.query}" if request.url.query else ""),
    }
    return templates.TemplateResponse(request, name, {**base, **ctx})
