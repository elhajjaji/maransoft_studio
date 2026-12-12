"""Business logic of the tracking register.

In-memory storage protected by a lock: enough to get started and for the tests.
For production, replace it with a repository (SQLAlchemy 2 + Alembic) with the same interface.
"""

import threading
import unicodedata
import uuid
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from {{package_name}}.schemas import (
    STATUS_LABELS,
    JournalEntry,
    Stats,
    Subject,
    SubjectCreate,
    SubjectUpdate,
)

Clock = Callable[[], datetime]
JOURNAL_SIZE = 200
FIELD_LABELS = {
    "title": "title",
    "category": "category",
    "summary": "summary",
    "tags": "tags",
}


class SubjectNotFoundError(LookupError):
    def __init__(self, subject_id: str) -> None:
        super().__init__(f"Topic not found: {subject_id}")
        self.subject_id = subject_id


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


def _haystack(subject: Subject) -> str:
    return _normalize(" ".join([subject.title, subject.summary, subject.version, *subject.tags]))


def _describe(before: Subject, after: Subject) -> str:
    parts: list[str] = []
    if before.status != after.status:
        old, new = STATUS_LABELS[before.status], STATUS_LABELS[after.status]
        parts.append(f"status {old} → {new}")
    if before.version != after.version:
        parts.append(f"version {before.version} → {after.version}")
    edited: list[str] = []
    for name, label in FIELD_LABELS.items():
        if getattr(before, name) != getattr(after, name):
            edited.append(label)
    if edited:
        parts.append("updated: " + ", ".join(edited))
    text = "; ".join(parts) or "updated"
    return text[0].upper() + text[1:]


class SubjectService:
    def __init__(self, clock: Clock = _utcnow) -> None:
        self._clock = clock
        self._subjects: dict[str, Subject] = {}
        self._journal: list[JournalEntry] = []
        self._lock = threading.Lock()

    def search(self, q: str | None = None, category: str | None = None) -> list[Subject]:
        with self._lock:
            items = list(self._subjects.values())
        if category:
            items = [s for s in items if s.category == category]
        if q:
            needle = _normalize(q)
            items = [s for s in items if needle in _haystack(s)]
        return sorted(items, key=lambda s: s.updated_at, reverse=True)

    def get(self, subject_id: str) -> Subject:
        with self._lock:
            return self._get_locked(subject_id)

    def create(self, data: SubjectCreate, *, at: datetime | None = None) -> Subject:
        now = at or self._clock()
        subject = Subject(
            id=uuid.uuid4().hex[:12], created_at=now, updated_at=now, **data.model_dump()
        )
        with self._lock:
            self._subjects[subject.id] = subject
            self._log(subject, "Topic created", now)
        return subject

    def update(self, subject_id: str, data: SubjectUpdate) -> Subject:
        changes = data.model_dump(exclude_unset=True, exclude_none=True)
        with self._lock:
            current = self._get_locked(subject_id)
            if all(getattr(current, key) == value for key, value in changes.items()):
                return current
            now = self._clock()
            updated = current.model_copy(update={**changes, "updated_at": now})
            self._subjects[subject_id] = updated
            self._log(updated, _describe(current, updated), now)
        return updated

    def delete(self, subject_id: str) -> None:
        with self._lock:
            subject = self._subjects.pop(subject_id, None)
            if subject is None:
                raise SubjectNotFoundError(subject_id)
            self._log(subject, "Topic deleted", self._clock())

    def journal(self, limit: int = 20) -> list[JournalEntry]:
        with self._lock:
            # With equal timestamps, the entry added last comes first.
            ranked = sorted(enumerate(self._journal), key=lambda p: (p[1].at, p[0]), reverse=True)
        return [entry for _, entry in ranked[:limit]]

    def stats(self) -> Stats:
        with self._lock:
            items = list(self._subjects.values())
        return Stats(
            total=len(items),
            by_status=dict(Counter(s.status.value for s in items)),
            by_category=dict(Counter(s.category for s in items)),
            last_update=max((s.updated_at for s in items), default=None),
        )

    def _get_locked(self, subject_id: str) -> Subject:
        try:
            return self._subjects[subject_id]
        except KeyError:
            raise SubjectNotFoundError(subject_id) from None

    def _log(self, subject: Subject, message: str, at: datetime) -> None:
        entry = JournalEntry(
            at=at,
            subject_id=subject.id,
            subject_title=subject.title,
            category=subject.category,
            message=message,
        )
        self._journal.append(entry)
        del self._journal[:-JOURNAL_SIZE]


_DEMO: tuple[tuple[int, dict[str, object]], ...] = (
    (
        15,
        {
            "title": "Internal applications portal",
            "category": "projects",
            "summary": "Single entry point to the department's applications.",
            "tags": ["Portal", "UX"],
            "version": "v1.0",
            "status": "approved",
        },
    ),
    (
        9,
        {
            "title": "Application development harness",
            "category": "projects",
            "summary": "Tooled specification, plan, TDD, review and delivery for each app.",
            "tags": ["AI agents", "Quality"],
            "version": "v0.3",
            "status": "proposed",
        },
    ),
    (
        8,
        {
            "title": "Git workshop: submodules and versions",
            "category": "workshops",
            "summary": "Materials and minutes of the workshop on Git submodules.",
            "tags": ["Git", "Azure DevOps"],
        },
    ),
    (
        6,
        {
            "title": "Data platforms inventory",
            "category": "platforms",
            "summary": "Dated record of the components in service, versions and end of support.",
            "tags": ["Lifecycle", "Obsolescence"],
            "version": "v0.2",
        },
    ),
    (
        3,
        {
            "title": "Business requests dashboard",
            "category": "requests",
            "summary": "Tracking of incoming requests, their priority and the decisions on them.",
            "tags": ["Steering"],
            "status": "in-review",
        },
    ),
    (
        1,
        {
            "title": "Data flows catalogue (Zürich site)",
            "category": "requests",
            "summary": "Map of the flows between business applications and the data platform.",
            "tags": ["Data", "Flows"],
            "status": "proposed",
        },
    ),
)


def seed_demo_data(service: SubjectService) -> None:
    """Loads a few demo topics (can be disabled: APP_DEMO_DATA=false)."""
    now = datetime.now(UTC)
    for days_ago, payload in _DEMO:
        service.create(SubjectCreate.model_validate(payload), at=now - timedelta(days=days_ago))
