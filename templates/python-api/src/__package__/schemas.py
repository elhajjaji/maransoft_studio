"""Contrats d'entrée et de sortie de l'API du registre."""

from datetime import datetime
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator


class Status(StrEnum):
    """Étapes du cycle de vie d'un sujet, dans l'ordre."""

    BROUILLON = "brouillon"
    PROPOSITION = "proposition"
    EN_REVUE = "en-revue"
    VALIDE = "valide"
    ARCHIVE = "archive"


STATUS_LABELS: dict[Status, str] = {
    Status.BROUILLON: "Brouillon",
    Status.PROPOSITION: "Proposition",
    Status.EN_REVUE: "En revue",
    Status.VALIDE: "Validé",
    Status.ARCHIVE: "Archivé",
}


class Category(BaseModel):
    model_config = ConfigDict(frozen=True)

    slug: str
    label: str
    description: str


CATEGORIES: tuple[Category, ...] = (
    Category(
        slug="projets",
        label="Projets",
        description="Projets applicatifs et chantiers en cours.",
    ),
    Category(
        slug="demandes",
        label="Demandes",
        description="Besoins exprimés par les métiers, en attente d'arbitrage.",
    ),
    Category(
        slug="ateliers",
        label="Ateliers",
        description="Supports et comptes rendus d'ateliers.",
    ),
    Category(
        slug="plateformes",
        label="Plateformes",
        description="Plateformes en service : inventaire, cycle de vie, risques.",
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
        msg = f"catégorie inconnue, valeurs possibles : {expected}"
        raise ValueError(msg)
    return value


class SubjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Title
    category: str
    summary: Summary = ""
    tags: Tags = Field(default_factory=list)
    version: Version = "v0.1"
    status: Status = Status.BROUILLON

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
