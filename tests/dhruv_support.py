"""Real database and NLP fixtures shared by Dhruv's service tests."""

import uuid
from collections.abc import Sequence
from typing import Any, cast

from sqlalchemy import JSON, MetaData, Table, create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.app.models.candidate_fact import CandidateFact
from backend.app.models.enums import ClaimType, DocumentType, VerificationStatus
from backend.app.models.job_description import JobDescription
from backend.app.models.job_requirement import JobRequirement
from backend.app.models.resume_document import ResumeDocument

spacy: Any
try:
    import spacy as _spacy

    spacy = _spacy
    _SPACY_AVAILABLE = True
except ImportError:
    spacy = None
    _SPACY_AVAILABLE = False


def make_session() -> Session:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    metadata = MetaData()
    # Translate only the test DDL; production ORM and PostgreSQL schema stay intact.
    for model in (ResumeDocument, CandidateFact, JobDescription, JobRequirement):
        table = cast(Table, model.__table__).to_metadata(metadata)
        for column in table.columns:
            if isinstance(column.type, JSONB):
                column.type = JSON()
            if column.server_default is not None and "gen_random_uuid" in str(
                getattr(column.server_default, "arg", "")
            ):
                column.server_default = None
    metadata.create_all(engine)
    return Session(engine)


def make_nlp() -> Any:
    if spacy is None:
        raise RuntimeError("spaCy is not installed.")
    nlp = spacy.blank("en")
    nlp.add_pipe("sentencizer")
    ruler = cast(Any, nlp.add_pipe("entity_ruler"))
    ruler.add_patterns([{"label": "SKILL", "pattern": "Zig"}])
    return nlp


def seed_evidence(
    db: Session,
    statuses: Sequence[VerificationStatus] = (VerificationStatus.NEEDS_CONFIRMATION,),
) -> tuple[uuid.UUID, list[CandidateFact]]:
    candidate_id = uuid.uuid4()
    resume = ResumeDocument(
        id=uuid.uuid4(),
        candidate_id=candidate_id,
        document_type=DocumentType.MANUAL,
        filename=None,
        extracted_text="Developed Python APIs.",
        source_spans=[{"start": 0, "end": 22}],
    )
    db.add(resume)
    db.flush()
    facts = [
        CandidateFact(
            id=uuid.uuid4(),
            candidate_id=candidate_id,
            claim_text="Developed Python APIs.",
            original_claim_text="Developed Python APIs.",
            claim_type=ClaimType.SKILL,
            source_document_id=resume.id,
            source_span={"start": 0, "end": 22},
            verification_status=status,
            metadata_={"skills": ["Python"], "projects": ["API"]},
        )
        for status in statuses
    ]
    db.add_all(facts)
    db.commit()
    return candidate_id, facts
