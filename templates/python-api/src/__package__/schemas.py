"""Input and output contracts of the register API."""

from datetime import datetime
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator


class Status(StrEnum):
    """Lifecycle steps of a topic, in order."""

    DRAFT = "draft"
    PROPOSED = "proposed"
    IN_REVIEW = "in-review"
    APPROVED = "approved"
    ARCHIVED = "archived"


STATUS_LABELS: dict[Status, str] = {
    Status.DRAFT: "Draft",
    Status.PROPOSED: "Proposed",
    Status.IN_REVIEW: "In review",
    Status.APPROVED: "Approved",
    Status.ARCHIVED: "Archived",
}


class Category(BaseModel):
    model_config = ConfigDict(frozen=True)

    slug: str
    label: str
    description: str


CATEGORIES: tuple[Category, ...] = (
    Category(
        slug="projects",
        label="Projects",
        description="Application projects and ongoing work.",
    ),
    Category(
        slug="requests",
        label="Requests",
        description="Needs expressed by the business, awaiting a decision.",
    ),
    Category(
        slug="workshops",
        label="Workshops",
        description="Workshop materials and minutes.",
    ),
    Category(
        slug="platforms",
        label="Platforms",
        description="Platforms in service: inventory, lifecycle, risks.",
    ),
)
CATEGORY_SLUGS = frozenset(c.slug for c in CATEGORIES)

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=120)]
Summary = Annotated[str, StringConstraints(strip_whitespace=True, max_length=600)]
Version = Annotated[str, StringConstraints(pattern=r"^v\d+\.\d+$")]
Tag = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=30)]
Tags = Annotated[list[Tag], Field(max_length=8)]


def check_category(value: str) -> str:
    if value not in CATEGORY_SLUGS:
        expected = ", ".join(sorted(CATEGORY_SLUGS))
        msg = f"unknown category, possible values: {expected}"
        raise ValueError(msg)
    return value


class SubjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Title
    category: str
    summary: Summary = ""
    tags: Tags = Field(default_factory=list)
    version: Version = "v0.1"
    status: Status = Status.DRAFT

    @field_validator("category")
    @classmethod
    def known_category(cls, value: str) -> str:
        return check_category(value)


class SubjectUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Title | None = None
    category: str | None = None
    summary: Summary | None = None
    tags: Tags | None = None
    version: Version | None = None
    status: Status | None = None

    @field_validator("category")
    @classmethod
    def known_category(cls, value: str | None) -> str | None:
        return None if value is None else check_category(value)


class Subject(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    title: str
    category: str
    summary: str
    tags: list[str]
    version: str
    status: Status
    created_at: datetime
    updated_at: datetime


class JournalEntry(BaseModel):
    at: datetime
    subject_id: str
    subject_title: str
    category: str
    message: str


class Stats(BaseModel):
    total: int
    by_status: dict[str, int]
    by_category: dict[str, int]
    last_update: datetime | None


class StatusInfo(BaseModel):
    slug: Status
    label: str


class Meta(BaseModel):
    categories: list[Category]
    statuses: list[StatusInfo]
