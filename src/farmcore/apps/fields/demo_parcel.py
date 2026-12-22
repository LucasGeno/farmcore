"""Identity guard for offline parcel context in the IGN demo."""

from sqlalchemy import select

from farmcore.apps.fields.seed import IGN_SOURCE
from farmcore.core.access import ScopedRepository
from farmcore.core.models.canonical import ExtId, Parcel
from farmcore.settings import Settings


def demo_ign_key(repo: ScopedRepository, parcel: Parcel, settings: Settings) -> str | None:
    """Resolve the exact seeded IGN alias on the designated demo farm."""
    if (
        not settings.demo_mode
        or repo.farm_id not in settings.demo_farm_ids
        or parcel.farm_id != repo.farm_id
        or not parcel.iacs_id
    ):
        return None

    identity = select(ExtId.key).where(
        ExtId.source == IGN_SOURCE,
        ExtId.model == Parcel.__tablename__,
        ExtId.res_id == parcel.id,
        ExtId.key == parcel.iacs_id,
    )
    return repo.execute(identity, scope="fields:read", resource="ext_id").scalar_one_or_none()
