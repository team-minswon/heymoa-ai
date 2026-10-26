"""영어 주장 판정 지시문이 한국어판과 같은 자리·같은 답 어휘를 갖고, 영어 실행에서만 골리는가."""

import re
from enum import StrEnum

import pytest

from benchmarks.experiment.definition import Workflow
from benchmarks.grading.claims.model_io.inputs import Exchange
from benchmarks.grading.claims.model_io.outputs import (
    ClaimKind,
    CoverageLabel,
    JudgedStatus,
    LabelStatus,
    SupportLabel,
)
from benchmarks.grading.claims.model_io.rendering import (
    render_coverage,
    render_decomposition,
    render_label,
)
from benchmarks.grading.claims.templates import ClaimPromptSnapshot, ClaimTask, load_prompt
from heymoa.domain.value_objects.language import Language
from tests.unit.benchmarks.grading.claims.fixtures.samples import COVERAGE, DECOMPOSITION, label

EN = ClaimPromptSnapshot.load(Language.EN)
KO = ClaimPromptSnapshot.load()
TRANSLATED = (ClaimTask.DECOMPOSITION, ClaimTask.LABEL, ClaimTask.COVERAGE)

_SLOT = re.compile(r"<([^<>/\s]+)>\{[^{}\n]+\}</\1>|\{([^{}\n]+)\}")
_LANE = re.compile(r'^- ([^:\n]+): "', re.MULTILINE)

_ANSWERS: dict[ClaimTask, tuple[type[StrEnum], ...]] = {
    ClaimTask.DECOMPOSITION: (ClaimKind,),
    ClaimTask.LABEL: (LabelStatus, SupportLabel),
    ClaimTask.COVERAGE: (JudgedStatus, CoverageLabel),
}


def _slots(text: str) -> list[str]:
    return [tag or bare for tag, bare in _SLOT.findall(text)]


def test_한국어_스냅숏은_언어를_주지_않았을_때와_같다() -> None:
    assert ClaimPromptSnapshot.load(Language.KO) == KO


@pytest.mark.parametrize("task", list(ClaimTask), ids=str)
def test_한국어_스냅숏은_한국어_프롬프트_파일_그대로다(task: ClaimTask) -> None:
    assert KO.prompt(task) == load_prompt(task)


@pytest.mark.parametrize("task", TRANSLATED, ids=str)
def test_영어_스냅숏은_옮긴_과제를_영어로_읽는다(task: ClaimTask) -> None:
    assert EN.prompt(task).startswith("You ")


@pytest.mark.parametrize("task", [ClaimTask.RELATION, ClaimTask.PAIR], ids=str)
def test_옮기지_않은_과제는_영어_스냅숏에서도_한국어다(task: ClaimTask) -> None:
    assert EN.prompt(task) == KO.prompt(task)


@pytest.mark.parametrize("task", TRANSLATED, ids=str)
def test_영어_지시문은_한국어와_같은_자리를_같은_순서로_갖는다(task: ClaimTask) -> None:
    assert _slots(EN.prompt(task)) == _slots(KO.prompt(task))


def test_영어_라벨_지시문은_lane_별_근거_범위_줄을_모두_갖는다() -> None:
    assert _LANE.findall(EN.prompt(ClaimTask.LABEL)) == _LANE.findall(KO.prompt(ClaimTask.LABEL))


@pytest.mark.parametrize("task", TRANSLATED, ids=str)
def test_영어_지시문은_답_어휘를_스키마_값_그대로_적는다(task: ClaimTask) -> None:
    text = EN.prompt(task)
    assert [v for kind in _ANSWERS[task] for v in kind if v.value not in text] == []


def test_영어_라벨_렌더는_고른_lane_문장만_싣는다() -> None:
    rendered = render_label(label(Workflow.MEETING_SUMMARY), EN)
    assert ("end of the meeting" in rendered, "- 채팅:" in rendered) == (True, False)


def test_영어_라벨_렌더는_범위와_빈_이력을_영어로_적는다() -> None:
    rendered = render_label(label(), EN)
    assert (
        "<범위>Required range: [1]~[3]\nLoaded range: [1]~[3]</범위>" in rendered,
        "<대화_이력>none</대화_이력>" in rendered,
    ) == (True, True)


def test_영어_라벨_렌더는_대화_이력을_영어로_적는다() -> None:
    history = (Exchange("When do we deploy?", "Friday"),)
    rendered = render_label(label(Workflow.CHAT, history), EN)
    assert "Question: When do we deploy?\nAnswer: Friday" in rendered


def test_영어_분해_렌더는_원천을_영어_태그로_싣는다() -> None:
    assert '<source id="' in render_decomposition(DECOMPOSITION, EN)


def test_영어_포함_렌더는_문장_수와_종류를_영어로_적는다() -> None:
    rendered = render_coverage(COVERAGE, EN)
    assert ("Total sentences:" in rendered, "(kind: " in rendered) == (True, True)


def test_한국어_렌더는_스냅숏을_주든_안_주든_같다() -> None:
    assert render_coverage(COVERAGE, KO) == render_coverage(COVERAGE)
