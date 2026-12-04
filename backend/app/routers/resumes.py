"""
API router for resume ingestion and export endpoints.

    POST /api/resumes/upload                   — upload a PDF or DOCX file
    POST /api/resumes/manual                   — submit manually typed resume text
    GET  /api/resumes/{id}                     — retrieve a resume document
    GET  /api/resumes/versions/{id}/download   — export a ResumeVersion as txt or pdf

Requirements: 1.1–1.12, 9.4–9.6
"""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import JSONResponse, Response
from sqlalchemy.orm import Session

from backend.app.database import get_db
from backend.app.response import success_response
from backend.app.schemas.ingestion import ManualIngestionRequest, ResumeDocumentResponse
from backend.app.services import evidence_extractor, export_service, ingestion_service

router = APIRouter(tags=["resumes"])


@router.post("/resumes/upload")
async def upload_resume(
    file: UploadFile = File(...),
    candidate_id: uuid.UUID = Form(...),
    db: Session = Depends(get_db),
) -> JSONResponse:
    """
    Ingest a PDF or DOCX resume file.

    Automatically triggers evidence extraction on success.
    """
    file_data = await file.read()
    resume = ingestion_service.ingest_file(
        db=db,
        file_data=file_data,
        filename=file.filename or "unknown",
        content_type=file.content_type or "application/octet-stream",
        candidate_id=candidate_id,
    )

    # Auto-trigger evidence extraction (Task 5 → Task 6 integration)
    evidence_extractor.extract(db=db, resume=resume)

    doc_response = ResumeDocumentResponse.model_validate(resume)
    return success_response(doc_response.model_dump(mode="json"), status_code=201)


@router.post("/resumes/manual")
async def manual_resume(
    body: ManualIngestionRequest,
    db: Session = Depends(get_db),
) -> JSONResponse:
    """
    Ingest manually entered resume text (1–50,000 chars).

    Automatically triggers evidence extraction on success.
    """
    resume = ingestion_service.ingest_manual(
        db=db,
        text=body.text,
        candidate_id=body.candidate_id,
    )

    # Auto-trigger evidence extraction
    evidence_extractor.extract(db=db, resume=resume)

    doc_response = ResumeDocumentResponse.model_validate(resume)
    return success_response(doc_response.model_dump(mode="json"), status_code=201)


@router.get("/resumes/versions/{version_id}/download")
async def download_resume_version(
    version_id: uuid.UUID,
    format: Literal["txt", "pdf"] = Query("txt"),
    db: Session = Depends(get_db),
) -> Response:
    """Download a persisted ResumeVersion in `.txt` or `.pdf` format."""
    version = export_service.get_version(db=db, version_id=version_id)
    if format == "pdf":
        content = export_service.export_pdf(version)
        media_type = "application/pdf"
    else:
        content = export_service.export_txt(version)
        media_type = "text/plain; charset=utf-8"

    filename = f"revised_resume_v{version.version_number}.{format}"
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/resumes/{resume_id}")
async def get_resume(
    resume_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> JSONResponse:
    """Retrieve a resume document by ID."""
    resume = ingestion_service.get_resume(db=db, resume_id=resume_id)
    doc_response = ResumeDocumentResponse.model_validate(resume)
    return success_response(doc_response.model_dump(mode="json"))
