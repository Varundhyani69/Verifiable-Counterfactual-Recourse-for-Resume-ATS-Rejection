"""
Export Service.

Applies accepted ProposedEdits to create a new immutable ResumeVersion
(never mutating the original ResumeDocument or v1 baseline) and renders
clean `.txt` and `.pdf` (reportlab) downloads.

Public API:
    apply_edits(db, base_version, accepted_edits, jd_text=None, threshold=0.5) -> ResumeVersion
    export_txt(version) -> bytes
    export_pdf(version) -> bytes

Requirements: 9.1–9.6
"""

from __future__ import annotations

import io
import logging
import re
import unicodedata
import uuid
from xml.sax.saxutils import escape

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.exceptions import ExportFailedError, ResourceNotFoundError, ScoringError
from backend.app.models.enums import ATSDecision, EditType, VerificationStatus
from backend.app.models.proposed_edit import ProposedEdit
from backend.app.models.resume_version import ResumeVersion

_logger = logging.getLogger(__name__)

_UNICODE_PUNCT_MAP = {
    "\u2018": "'",
    "\u2019": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u2013": "-",
    "\u2014": "-",
    "\u2212": "-",
    "\u2022": "-",
    "\u25cf": "-",
    "\u25e6": "-",
    "\u2026": "...",
    "\u00a0": " ",
}


def _pdf_safe_text(raw: str) -> str:
    """Normalize Unicode punctuation for Helvetica PDF rendering and XML-escape."""
    normalized = unicodedata.normalize("NFKC", raw)
    for src, dst in _UNICODE_PUNCT_MAP.items():
        normalized = normalized.replace(src, dst)
    # Encode/decode via latin-1 to ensure ReportLab standard fonts never drop bytes
    safe_bytes = normalized.encode("latin-1", errors="replace")
    return escape(safe_bytes.decode("latin-1"))


def _move_section_before(text: str, section_to_move: str, target_section: str) -> str:
    """
    Move a named section block so it appears immediately before *target_section*.

    Falls back to returning *text* unchanged if either heading is not found.
    """
    lines = text.split("\n")
    src_idx: int | None = None
    tgt_idx: int | None = None
    for i, line in enumerate(lines):
        stripped = line.strip()
        if src_idx is None and stripped.lower() == section_to_move.lower():
            src_idx = i
        if tgt_idx is None and stripped.lower() == target_section.lower():
            tgt_idx = i

    if src_idx is None or tgt_idx is None or src_idx <= tgt_idx:
        return text

    # Find end of `section_to_move` block (next recognized section heading)
    section_signals = {
        "experience", "education", "skills", "projects", "certifications",
        "achievements", "summary", "objective", "publications", "awards",
        "responsibilities", "work history", "employment", "qualifications",
    }
    end_idx = len(lines)
    for j in range(src_idx + 1, len(lines)):
        s = lines[j].strip().lower()
        is_heading = (
            bool(s)
            and len(s) < 40
            and any(sig in s for sig in section_signals)
            and not s.startswith(("-", "•", "*"))
        )
        if is_heading:
            end_idx = j
            break

    block = lines[src_idx:end_idx]
    remaining = lines[:src_idx] + lines[end_idx:]
    # Recalculate target index in remaining (unchanged since src_idx > tgt_idx)
    new_lines = remaining[:tgt_idx] + block + [""] + remaining[tgt_idx:]
    return "\n".join(new_lines)


def _normalize_term_in_text(text: str, alias: str, canonical: str) -> str:
    """
    Replace standalone occurrences of *alias* with *canonical* safely.

    Uses ``(?<!\\w)...(?!\\w)`` boundaries so technical tokens such as
    ``C++``, ``C#``, ``CI/CD``, and ``.NET`` match reliably, while skipping
    occurrences already expanded to *canonical* (e.g. ``Node`` inside
    ``Node.js``) or immediately preceded by *canonical* (e.g. ``Python (py)``).
    """
    if not alias:
        return text
    pattern = re.compile(r"(?<!\w)" + re.escape(alias) + r"(?!\w)", re.IGNORECASE)
    canon_low = canonical.lower()

    def _replace(match: re.Match[str]) -> str:
        start = match.start()
        if canon_low and text[start:start + len(canonical)].lower() == canon_low:
            return match.group(0)
        ctx_start = max(0, start - len(canonical) - 4)
        prefix = text[ctx_start:start].lower()
        if canon_low and canon_low in prefix:
            return match.group(0)
        return canonical

    return pattern.sub(_replace, text)


def render_revised_text_with_report(
    base_text: str,
    accepted_edits: list[ProposedEdit],
    *,
    skip_unsupported: bool = True,
    strip_output: bool = True,
) -> tuple[str, list[uuid.UUID], list[dict[str, str]]]:
    """
    Apply a list of ProposedEdits to *base_text* and return a transparency report.

    Applies structural/sentence edits first (while original spans still match
    verbatim), then section reorganizations, then global terminology
    normalizations so earlier replacements never break later span matches.

    Returns:
        `(rendered_text, applied_edit_ids, skipped_edits)`
        where each item in `skipped_edits` has `{"edit_id": ..., "reason": ...}`.
    """
    def _edit_priority(edit: ProposedEdit) -> int:
        et = (
            edit.edit_type.value
            if hasattr(edit.edit_type, "value")
            else str(edit.edit_type)
        )
        if et == EditType.NORMALIZE_TERMINOLOGY.value:
            return 2
        if et == EditType.REORGANIZE_SECTIONS.value:
            return 1
        return 0

    ordered_edits = sorted(accepted_edits, key=_edit_priority)
    updated = base_text
    applied_ids: list[uuid.UUID] = []
    skipped: list[dict[str, str]] = []

    for edit in ordered_edits:
        orig = edit.original_text or ""
        prop = edit.proposed_text or ""
        edit_type = (
            edit.edit_type.value
            if hasattr(edit.edit_type, "value")
            else str(edit.edit_type)
        )

        # Ignore any rejected/unsupported edits when rendering exports
        status = (
            edit.verification_status.value
            if hasattr(edit.verification_status, "value")
            else str(edit.verification_status)
        )
        if skip_unsupported and status == VerificationStatus.UNSUPPORTED.value:
            skipped.append({"edit_id": str(edit.id), "reason": "unsupported"})
            continue

        if edit_type == EditType.REORGANIZE_SECTIONS.value or prop.startswith("Move '"):
            match = re.match(r"^Move '(.+?)' before '(.+?)'$", prop)
            if match:
                before_move = updated
                updated = _move_section_before(updated, match.group(1), match.group(2))
                if updated != before_move:
                    applied_ids.append(edit.id)
                else:
                    skipped.append({"edit_id": str(edit.id), "reason": "section_not_moved"})
            else:
                skipped.append(
                    {"edit_id": str(edit.id), "reason": "invalid_reorganize_instruction"}
                )
            continue

        clean_prop = (
            prop.removeprefix("[Highlighted] ")
            if prop.startswith("[Highlighted] ")
            else prop
        )

        if edit_type == EditType.REMOVE_REDUNDANCY.value and orig == prop:
            if orig and orig in updated:
                updated = updated.replace(orig, "", 1).replace("\n\n\n", "\n\n")
                applied_ids.append(edit.id)
            else:
                skipped.append({"edit_id": str(edit.id), "reason": "original_text_not_found"})
            continue

        if edit_type == EditType.NORMALIZE_TERMINOLOGY.value and orig:
            before_norm = updated
            updated = _normalize_term_in_text(updated, orig, clean_prop)
            if updated != before_norm or clean_prop.lower() in updated.lower():
                applied_ids.append(edit.id)
            else:
                skipped.append({"edit_id": str(edit.id), "reason": "term_not_found"})
            continue

        if orig and orig in updated:
            updated = updated.replace(orig, clean_prop, 1)
            applied_ids.append(edit.id)
        elif orig and orig.lower() in updated.lower():
            idx = updated.lower().find(orig.lower())
            if idx >= 0:
                updated = updated[:idx] + clean_prop + updated[idx + len(orig):]
                applied_ids.append(edit.id)
            else:
                skipped.append({"edit_id": str(edit.id), "reason": "original_text_not_found"})
        else:
            skipped.append({"edit_id": str(edit.id), "reason": "original_text_not_found"})

    final_text = updated.strip() if strip_output else updated
    return final_text, applied_ids, skipped


def render_revised_text(
    base_text: str,
    accepted_edits: list[ProposedEdit],
    *,
    skip_unsupported: bool = True,
    strip_output: bool = True,
) -> str:
    """
    Apply a list of ProposedEdits to *base_text* cleanly via the shared renderer.
    """
    rendered, _, _ = render_revised_text_with_report(
        base_text,
        accepted_edits,
        skip_unsupported=skip_unsupported,
        strip_output=strip_output,
    )
    return rendered


def apply_edits(
    *,
    db: Session,
    base_version: ResumeVersion,
    accepted_edits: list[ProposedEdit],
    jd_text: str | None = None,
    threshold: float = 0.5,
    skill_overlap_weight: float = 0.5,
    sbert_weight: float = 0.5,
    commit: bool = True,
) -> ResumeVersion:
    """
    Create a new ResumeVersion by applying *accepted_edits* to *base_version*.

    Never mutates `base_version` or the original `ResumeDocument`.
    If *jd_text* is supplied, recalculates ATS score via the configured
    `ats_scorer.score` and fails cleanly rather than saving a stale score.
    """
    revised_content = render_revised_text(base_version.content, accepted_edits)

    ats_score_val = base_version.ats_score
    decision_val = base_version.decision

    if jd_text is not None and jd_text.strip():
        try:
            from backend.app.services.ats_scorer import ScoringConfig
            from backend.app.services.ats_scorer import score as ats_score

            score_res = ats_score(
                resume_text=revised_content,
                jd_text=jd_text,
                config=ScoringConfig(
                    skill_overlap_weight=skill_overlap_weight,
                    sbert_weight=sbert_weight,
                    threshold=threshold,
                    sbert_model_name="all-MiniLM-L6-v2",
                ),
            )
            ats_score_val = score_res.total_score
            decision_val = (
                ATSDecision.PASS if score_res.decision == "pass" else ATSDecision.FAIL
            )
        except ScoringError:
            db.rollback()
            raise
        except Exception as exc:
            _logger.exception("ATS recalculation failed during apply_edits: %s", exc)
            db.rollback()
            raise ScoringError(f"Final ATS recalculation failed: {exc}") from exc

    max_ver = db.execute(
        select(func.max(ResumeVersion.version_number)).where(
            ResumeVersion.original_resume_id == base_version.original_resume_id
        )
    ).scalar()
    next_version = (max_ver or 0) + 1

    new_version = ResumeVersion(
        id=uuid.uuid4(),
        original_resume_id=base_version.original_resume_id,
        version_number=next_version,
        content=revised_content,
        ats_score=ats_score_val,
        decision=decision_val,
    )
    db.add(new_version)
    if commit:
        db.commit()
        db.refresh(new_version)
    else:
        db.flush()
    return new_version


def get_version(*, db: Session, version_id: uuid.UUID) -> ResumeVersion:
    """Fetch a ResumeVersion by primary key or raise ResourceNotFoundError."""
    version = db.get(ResumeVersion, version_id)
    if version is None:
        raise ResourceNotFoundError("ResumeVersion", str(version_id))
    return version


def export_txt(version: ResumeVersion) -> bytes:
    """Serialize a ResumeVersion's content to UTF-8 plain-text bytes."""
    try:
        if version.content is None:
            raise ValueError("ResumeVersion content is missing.")
        return version.content.encode("utf-8")
    except Exception as exc:
        raise ExportFailedError(str(exc)) from exc


def export_pdf(version: ResumeVersion) -> bytes:
    """Render a ResumeVersion's content to a clean multi-page PDF document using reportlab."""
    try:
        from reportlab.lib.pagesizes import LETTER
        from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
        from reportlab.lib.units import inch
        from reportlab.platypus import (
            Paragraph,
            SimpleDocTemplate,
            Spacer,
        )

        if version.content is None:
            raise ValueError("ResumeVersion content is missing.")

        buf = io.BytesIO()
        doc = SimpleDocTemplate(
            buf,
            pagesize=LETTER,
            leftMargin=0.75 * inch,
            rightMargin=0.75 * inch,
            topMargin=0.75 * inch,
            bottomMargin=0.75 * inch,
            title=f"Resume v{version.version_number}",
        )
        styles = getSampleStyleSheet()
        body_style = styles["Normal"]
        heading_style = styles["Heading2"]
        body_style.fontSize = 10.5
        body_style.leading = 14
        bullet_style = ParagraphStyle(
            "ResumeBullet",
            parent=body_style,
            leftIndent=16,
            firstLineIndent=-10,
            spaceAfter=2,
        )

        section_headings = {
            "summary", "experience", "education", "skills", "projects",
            "certifications", "achievements", "objective", "publications",
            "awards", "qualifications", "work history", "employment",
        }

        story: list[object] = []
        non_empty_idx = 0
        for raw_line in version.content.splitlines():
            line = raw_line.strip()
            if not line:
                story.append(Spacer(1, 6))
                continue

            safe_line = _pdf_safe_text(line)
            if non_empty_idx == 0:
                story.append(Paragraph(f"<b>{safe_line}</b>", styles["Title"]))
            elif line.lower().rstrip(":") in section_headings and len(line) < 60:
                story.append(Spacer(1, 4))
                story.append(Paragraph(safe_line, heading_style))
            elif line.startswith(("- ", "* ", "• ")):
                bullet_body = _pdf_safe_text(line[2:].strip())
                story.append(Paragraph(f"&bull; {bullet_body}", bullet_style))
            else:
                story.append(Paragraph(safe_line, body_style))
            non_empty_idx += 1

        if not story:
            story.append(Paragraph(" ", body_style))

        doc.build(story)
        return buf.getvalue()
    except ExportFailedError:
        raise
    except Exception as exc:
        raise ExportFailedError(str(exc)) from exc
