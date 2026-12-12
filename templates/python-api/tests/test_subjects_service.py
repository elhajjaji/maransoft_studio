from datetime import UTC, datetime

from {{package_name}}.schemas import (
    Status,
    SubjectCreate,
    SubjectUpdate,
)
from {{package_name}}.services.subjects import SubjectService

FIXED = datetime(2026, 1, 15, 9, 30, tzinfo=UTC)


def test_empty_service_has_no_last_update() -> None:
    stats = SubjectService(clock=lambda: FIXED).stats()

    assert stats.total == 0
    assert stats.last_update is None


def test_update_describes_every_change() -> None:
    service = SubjectService(clock=lambda: FIXED)
    subject = service.create(SubjectCreate(title="Initial topic", category="projects"))

    service.update(
        subject.id,
        SubjectUpdate(status=Status.APPROVED, version="v1.0", title="Renamed topic", tags=["x"]),
    )

    message = service.journal(limit=1)[0].message
    assert message.startswith("Status Draft → Approved; version v0.1 → v1.0")
    assert message.endswith("updated: title, tags")


def test_search_matches_tags() -> None:
    service = SubjectService(clock=lambda: FIXED)
    service.create(SubjectCreate(title="Tagged topic", category="workshops", tags=["Kubernetes"]))

    assert [s.title for s in service.search(q="kubernetes")] == ["Tagged topic"]
