"""Routes du registre de suivi (consommées par l'interface web)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status

from {{package_name}}.schemas import (
    CATEGORIES,
    STATUS_LABELS,
    JournalEntry,
    Meta,
    Stats,
    StatusInfo,
    Subject,
    SubjectCreate,
    SubjectUpdate,
)
from {{package_name}}.services.subjects import SubjectService

router = APIRouter(prefix="/api", tags=["registre"])


def get_service(request: Request) -> SubjectService:
    service: SubjectService = request.app.state.subjects
    return service


Service = Annotated[SubjectService, Depends(get_service)]


@router.get("/meta")
def meta() -> Meta:
    statuses = [StatusInfo(slug=slug, label=label) for slug, label in STATUS_LABELS.items()]
    return Meta(categories=list(CATEGORIES), statuses=statuses)


@router.get("/sujets")
def list_subjects(
    service: Service,
    q: Annotated[str | None, Query(max_length=100)] = None,
    category: Annotated[str | None, Query(max_length=40)] = None,
) -> list[Subject]:
    return service.search(q=q, category=category)


@router.post("/sujets", status_code=status.HTTP_201_CREATED)
def create_subject(data: SubjectCreate, service: Service) -> Subject:
    return service.create(data)


@router.get("/sujets/{subject_id}")
def get_subject(subject_id: str, service: Service) -> Subject:
    return service.get(subject_id)


@router.patch("/sujets/{subject_id}")
def update_subject(subject_id: str, data: SubjectUpdate, service: Service) -> Subject:
    return service.update(subject_id, data)


@router.delete("/sujets/{subject_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_subject(subject_id: str, service: Service) -> None:
    service.delete(subject_id)


@router.get("/journal")
def journal(
    service: Service, limit: Annotated[int, Query(ge=1, le=100)] = 20
) -> list[JournalEntry]:
    return service.journal(limit)


@router.get("/stats")
def stats(service: Service) -> Stats:
    return service.stats()
