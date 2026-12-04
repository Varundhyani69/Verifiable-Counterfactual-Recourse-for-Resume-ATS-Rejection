"""Task 7.4: requirement coverage, NLP extraction, validation and persistence."""

import uuid
from collections.abc import Generator
from unittest.mock import MagicMock

import pytest
from sqlalchemy import func, select

from tests.dhruv_support import _SPACY_AVAILABLE

pytestmark = pytest.mark.skipif(
    not _SPACY_AVAILABLE, reason="spaCy not installed"
)

from backend.app.exceptions import (  # noqa: E402
    ResourceNotFoundError,
    TextEmptyError,
    TextTooLongError,
)
from backend.app.models.enums import ExtractionType, ImportanceLevel, RequirementType  # noqa: E402
from backend.app.models.job_description import JobDescription  # noqa: E402
from backend.app.services.jd_analyzer import JDAnalyzer, normalize_skill  # noqa: E402
from tests.dhruv_support import make_nlp, make_session  # noqa: E402


@pytest.fixture
def analyzer() -> Generator[JDAnalyzer, None, None]:
    with make_session() as db:
        yield JDAnalyzer(db, nlp=make_nlp())


@pytest.mark.parametrize(
    "signal,expected",
    [
        ("must have", "required"),
        ("required", "required"),
        ("must", "required"),
        ("preferred", "preferred"),
        ("nice to have", "preferred"),
        ("desired", "preferred"),
        ("plus", "preferred"),
        ("nice-to-have", "preferred"),
        ("", "required"),
    ],
)
def test_signal_mapping(analyzer: JDAnalyzer, signal: str, expected: str) -> None:
    _, requirements = analyzer.analyze(f"Python {signal}")
    assert len(requirements) == 1
    assert requirements[0].importance == expected


def test_all_categories_and_round_trip(analyzer: JDAnalyzer) -> None:
    text = (
        "Must have JS skills. Docker preferred. Develop backend services. "
        "Bachelor degree required. 5+ years Python experience. AWS certification desired."
    )
    jd, requirements = analyzer.analyze(text)
    assert {r.requirement_type for r in requirements} == set(RequirementType)
    assert "JavaScript" in requirements[0].normalized_skills
    assert analyzer.get_jd(jd.id).raw_text == text
    analyzer.db.expire_all()
    assert len(analyzer.get_jd(jd.id).requirements) == len(requirements)
    for requirement in requirements:
        span = requirement.source_span
        assert 0 <= span["start"] < span["end"] <= len(text)
        assert text[span["start"] : span["end"]] == requirement.requirement_text


@pytest.mark.parametrize(
    "text",
    [
        "Experience with QuantumWidget",
        "Must have QuantumWidget",
        "QuantumWidget preferred",
        "QuantumWidget is a plus",
    ],
)
def test_unknown_skill_preserved(analyzer: JDAnalyzer, text: str) -> None:
    _, requirements = analyzer.analyze(text)
    assert requirements[0].normalized_skills == ["QuantumWidget"]
    assert normalize_skill("Unmapped Skill") == "Unmapped Skill"


def test_ner_skill_extraction(analyzer: JDAnalyzer) -> None:
    _, requirements = analyzer.analyze("Zig")
    assert requirements[0].normalized_skills == ["Zig"]


def test_explicit_and_inferred_requirements(analyzer: JDAnalyzer) -> None:
    _, requirements = analyzer.analyze("Build predictive models.")
    assert [r.extraction_type for r in requirements] == [
        ExtractionType.EXPLICIT,
        ExtractionType.INFERRED,
    ]
    assert requirements[1].normalized_skills == ["Machine Learning"]


def test_heading_and_mixed_importance_scoping(analyzer: JDAnalyzer) -> None:
    _, requirements = analyzer.analyze(
        "Preferred skills:\nPython\nJS\nRequired skills:\nDocker\n"
        "Must have SQL, preferred Rust; Kubernetes required."
    )
    assert [r.importance for r in requirements] == [
        ImportanceLevel.PREFERRED,
        ImportanceLevel.PREFERRED,
        ImportanceLevel.REQUIRED,
        ImportanceLevel.REQUIRED,
        ImportanceLevel.PREFERRED,
        ImportanceLevel.REQUIRED,
    ]


def test_skill_lists_and_punctuation(analyzer: JDAnalyzer) -> None:
    _, requirements = analyzer.analyze("Must have C++, C#, Node.js and JS.")
    skills = [skill for requirement in requirements for skill in requirement.normalized_skills]
    assert skills == ["C++", "C#", "Node.js", "JavaScript"]


@pytest.mark.parametrize(
    "text", ["Python required and JS preferred", "Must have Python and JS preferred"]
)
def test_conjoined_requirements_keep_their_qualifiers(analyzer: JDAnalyzer, text: str) -> None:
    _, requirements = analyzer.analyze(text)
    assert [r.normalized_skills for r in requirements] == [["Python"], ["JavaScript"]]
    assert [r.importance for r in requirements] == ["required", "preferred"]


def test_real_spacy_pipeline() -> None:
    model = pytest.importorskip("en_core_web_sm")
    with make_session() as db:
        analyzer = JDAnalyzer(db, model.load())
        text = "Python required and JS preferred. Developing predictive models."
        _, requirements = analyzer.analyze(text)
        assert [r.importance for r in requirements[:2]] == ["required", "preferred"]
        assert any(r.extraction_type == ExtractionType.INFERRED for r in requirements)
        for requirement in requirements:
            span = requirement.source_span
            assert text[span["start"] : span["end"]] == requirement.requirement_text


def test_no_requirements_still_persists(analyzer: JDAnalyzer) -> None:
    jd, requirements = analyzer.analyze("Welcome to our company.")
    assert requirements == []
    assert analyzer.get_jd(jd.id).raw_text == "Welcome to our company."


@pytest.mark.parametrize(
    "text,error",
    [("", TextEmptyError), (" \n\t", TextEmptyError), ("a" * 10_001, TextTooLongError)],
)
def test_invalid_input_does_not_persist(
    analyzer: JDAnalyzer, text: str, error: type[Exception]
) -> None:
    with pytest.raises(error):
        analyzer.analyze(text)
    assert analyzer.db.scalar(select(func.count()).select_from(JobDescription)) == 0


def test_maximum_length_accepted(analyzer: JDAnalyzer) -> None:
    jd, _ = analyzer.analyze("Python" + " " * 9994)
    assert len(jd.raw_text) == 10_000


def test_missing_jd(analyzer: JDAnalyzer) -> None:
    with pytest.raises(ResourceNotFoundError):
        analyzer.get_jd(uuid.uuid4())


def test_failed_commit_rolls_back() -> None:
    db = MagicMock()
    db.commit.side_effect = RuntimeError("database unavailable")
    with pytest.raises(RuntimeError):
        JDAnalyzer(db, make_nlp()).analyze("Python required")
    db.rollback.assert_called_once()
