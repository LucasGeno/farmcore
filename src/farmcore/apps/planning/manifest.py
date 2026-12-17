"""Persistent planned spray jobs from stored advice; planned work is never completed work."""

from farmcore.core.manifest import Manifest

MANIFEST = Manifest(
    name="planning",
    version="0.1.0",
    summary="Planned spray jobs from stored advice, with revisions and farmer availability.",
    category="Crop protection",
    depends=("fields", "operations", "advisor", "forecast"),
    scopes=(
        "planning:read",
        "planning:write",
        "fields:read",
        "logs:read",
        "logs:write",
        "advice:read",
    ),
    models=("farmcore.apps.planning.models",),
    routes=(
        "farmcore.apps.planning.routes:router",
        "farmcore.apps.planning.resource_routes:router",
    ),
    demo_reset=("farmcore.apps.planning.demo:reset",),
    title="Planned jobs",
    nav=("Planned jobs", "/planning/"),
    nav_group="apps",
    nav_order=15,
    nav_icon="calendar",
    nav_access="member",
    icon="clipboard",
    color="wait",
    keywords={
        "en": ("planning", "planned", "job"),
        "fr": ("planification", "travaux planifiés"),
        "es": ("planificación", "trabajos planificados"),
        "it": ("pianificazione", "lavori pianificati"),
    },
    maturity="alpha",
)
