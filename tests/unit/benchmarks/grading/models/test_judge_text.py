"""판정 문장 파일이 내부 값마다 라벨 하나를 빠짐없이, 겹치지 않게 주는가."""

import pytest
from pydantic import ValidationError

from benchmarks.grading.models.judge_text import JudgeText, load_judge_text
from benchmarks.grading.subjects import PROPOSAL_KIND_LABELS
from heymoa.domain.value_objects.language import Language
from heymoa.domain.value_objects.proposals.proposal import ProposalKind


def _english(**labels: str) -> JudgeText:
    raw = load_judge_text(Language.EN).model_dump()
    raw["fix_tags"] |= labels
    return JudgeText.model_validate(raw)


def test_태그_라벨이_빠진_판정_문장은_읽지_않는다() -> None:
    raw = load_judge_text(Language.EN).model_dump()
    del raw["fix_tags"]["OWNER"]
    with pytest.raises(ValidationError):
        JudgeText.model_validate(raw)


def test_두_태그가_같은_라벨이면_판정_문장을_읽지_않는다() -> None:
    with pytest.raises(ValidationError):
        _english(OWNER="target")


def test_한국어_회의_명제_종류는_공용_표시_어휘와_같다() -> None:
    kinds = load_judge_text(Language.KO).meeting_subject

    assert {kind: kinds.kind(kind) for kind in ProposalKind} == PROPOSAL_KIND_LABELS


def test_명제_종류_이름이_빠진_회의_문구는_읽지_않는다() -> None:
    raw = load_judge_text(Language.EN).model_dump()
    del raw["meeting_subject"]["proposal_kinds"]["INSIGHT"]
    with pytest.raises(ValidationError):
        JudgeText.model_validate(raw)
