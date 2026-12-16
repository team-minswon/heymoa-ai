"""앵커 주석입니다. 주석 모델 둘은 게이트웨이 대역이라 돈이 안 듭니다."""

import re
from pathlib import Path
from typing import Any

import httpx
import pytest

from benchmarks.chat.cases import load_cases
from benchmarks.datasets.card import load_card
from benchmarks.datasets.loading import load_sessions
from benchmarks.datasets.restore import segment_id_of
from benchmarks.grading.claims import templates
from benchmarks.grading.models.client import build_judge_model
from benchmarks.grading.models.judge_text import load_judge_text
from benchmarks.grading.models.rubric import FixTag, Judgment, load_rubric, load_scale
from benchmarks.review.annotation import (
    AnnotationInput,
    Annotator,
    annotate_anchor,
    annotation_violation,
    load_annotation_prompt,
)
from benchmarks.review.inputs import (
    analysis_annotation_inputs,
    chat_annotation_inputs,
    live_annotation_inputs,
)
from heymoa.domain.value_objects.language import Language
from tests.paths import DATASETS, DOCS
from tests.unit.benchmarks.gateway import ToolCallGateway
from tests.unit.benchmarks.review.anchors import MARKERS, anchor

DRAFT = DOCS / "issues/APP-595-merge-pro-34-and-evaluation/docs/judge-prompts-draft.md"
CLAIM_PROMPTS = Path(templates.__file__).with_name("prompts")
"""판정 프롬프트 여섯 과제의 한 자리입니다. 주장 과제 다섯의 로더가 읽는 폴더입니다."""
SESSION = load_sessions(load_card("synthetic-meetings-2", root=DATASETS), root=DATASETS).sessions[0]
PROMPT = load_annotation_prompt(load_rubric("analysis-item"), load_scale())
UNIT = AnnotationInput(
    "baseline",
    "syn-deploy-01",
    "decisions-0",
    (
        ("전사", "[1] 민형: 배포가 전부 수동입니다."),
        ("산출", "[결정] 배포를 자동화한다\n근거 줄: [1]"),
    ),
)
SURE = {"reason": "[1] 이 결정을 그대로 뒷받침합니다.", "fix_tag": "없음", "grade": 5}


def _annotator(name: str, gateway: ToolCallGateway) -> Annotator:
    model = build_judge_model(
        name,
        "sk-test",
        "http://gateway.test/v1",
        timeout_seconds=5.0,
        max_retries=0,
        http_async_client=httpx.AsyncClient(transport=gateway),
    )
    return Annotator(name, model)


def _pair(first: ToolCallGateway, second: ToolCallGateway) -> tuple[Annotator, Annotator]:
    # 이름에 codex 가 들어가면 클라이언트가 Responses API 로 나가 Chat Completions 대역이 못 받습니다.
    return _annotator("openai/gpt-x", first), _annotator("anthropic/claude-x", second)


def test_앵커_주석_지시가_계약_초안의_블록과_글자까지_같다() -> None:
    section = DRAFT.read_text(encoding="utf-8").split("## 6. 앵커 주석", 1)[1]
    found = re.search(r"```text\n(.*?)\n```", section, re.DOTALL)
    assert found is not None and PROMPT.template == found.group(1) + "\n"


def test_앵커_주석_지시는_주장_판정_프롬프트와_한_자리에_있다() -> None:
    assert (CLAIM_PROMPTS / "anchor-annotation.md").read_text(encoding="utf-8") == PROMPT.template


def test_지시에_판정할_입력이_실린다() -> None:
    assert "<산출>[결정] 배포를 자동화한다" in PROMPT.render(UNIT)


def test_지시의_자리_표시가_모두_채워진다() -> None:
    assert "{" not in PROMPT.render(UNIT)


async def test_주석_모델_둘을_따로_부른다() -> None:
    first, second = ToolCallGateway(SURE), ToolCallGateway(SURE)
    await annotate_anchor(UNIT, PROMPT, _pair(first, second))
    assert (first.calls, second.calls) == (1, 1)


async def test_두_주석은_각자의_답을_갖는다() -> None:
    other = SURE | {"grade": 4, "fix_tag": "표현"}
    result = await annotate_anchor(
        UNIT, PROMPT, _pair(ToolCallGateway(SURE), ToolCallGateway(other))
    )
    assert (result.first.grade, result.second.grade) == (5, 4)


async def test_같은_클라이언트를_둘로_쓰면_거절한다() -> None:
    annotator = _annotator("openai/codex", ToolCallGateway(SURE))
    with pytest.raises(ValueError):
        await annotate_anchor(
            UNIT, PROMPT, (annotator, Annotator("anthropic/claude", annotator.model))
        )


async def test_필수_입력이_없으면_부르지_않는다() -> None:
    gateway = ToolCallGateway(SURE)
    unit = AnnotationInput("baseline", "c", "u", (("산출", ""),), missing=("산출",))
    await annotate_anchor(unit, PROMPT, _pair(gateway, ToolCallGateway(SURE)))
    assert gateway.calls == 0


async def test_필수_입력이_없으면_입력_불충분으로_남긴다() -> None:
    unit = AnnotationInput("baseline", "c", "u", (("산출", ""),), missing=("산출",))
    result = await annotate_anchor(
        unit, PROMPT, _pair(ToolCallGateway(SURE), ToolCallGateway(SURE))
    )
    assert result.first.failure.startswith("입력 불충분")


async def test_한_모델의_형식_오류는_그_주석만_실패다() -> None:
    broken = ToolCallGateway({"reason": "등급을 빠뜨렸습니다", "fix_tag": "없음"})
    result = await annotate_anchor(UNIT, PROMPT, _pair(broken, ToolCallGateway(SURE)))
    assert (result.first.grade, result.second.grade) == (None, 5)


async def test_호출부_검사를_어긴_답은_판정_실패다() -> None:
    tagged = ToolCallGateway(SURE | {"fix_tag": "표현"})
    result = await annotate_anchor(UNIT, PROMPT, _pair(tagged, ToolCallGateway(SURE)))
    assert result.first.grade is None


def test_5_인데_태그가_있으면_위반이다() -> None:
    assert annotation_violation(
        Judgment(grade=5, fix_tag=FixTag.WORDING, reason="문장만 다듬습니다")
    )


def test_3_인데_이유가_태그를_말하지_않으면_위반이다() -> None:
    judgment = Judgment(grade=3, fix_tag=FixTag.OWNER, reason="근거 줄이 다른 발화입니다")
    assert annotation_violation(judgment)


def test_3_의_태그와_이유가_같은_곳을_가리키면_위반이_아니다() -> None:
    judgment = Judgment(grade=3, fix_tag=FixTag.OWNER, reason="담당이 지원이 아니라 민형입니다")
    assert not annotation_violation(judgment)


def test_이유가_비면_위반이다() -> None:
    assert annotation_violation(Judgment(grade=4, fix_tag=FixTag.WORDING, reason=" "))


def test_분석_항목_내용이_비면_산출이_없는_입력이다() -> None:
    evidence = [segment_id_of(SESSION.session_id, 1).to_string()]
    row = {
        "condition": "baseline",
        "case_id": SESSION.session_id,
        "sections": {"decisions": [{"content": " ", "evidence": evidence}]},
    }
    (unit,) = analysis_annotation_inputs(row, SESSION)
    assert unit.missing == ("산출",)


def test_실시간_배치는_이전_명제가_없으면_확정_제외로_표시한다() -> None:
    row = {
        "condition": "baseline",
        "case_id": SESSION.session_id,
        "batches": [{"from": 1, "to": 6, "changes": [], "drops": 0}],
    }
    (unit,) = live_annotation_inputs(
        row, SESSION, context_lines=2, text=load_judge_text(Language.KO).live_subject
    )
    assert unit.limit


def test_채팅은_앞_턴의_답을_대화_이력에_싣는다() -> None:
    case = next(
        case
        for case in load_cases(DATASETS / "samples" / "chatbot-golden-11").values()
        if len(case.turns) >= 2
    )
    turns: list[dict[str, Any]] = [
        {
            "answer": f"{n}번째 답입니다",
            "failed": None,
            "tools": [],
            "contexts": [],
            "tool_args": {},
        }
        for n in range(1, len(case.turns) + 1)
    ]
    row = {"condition": "baseline", "case_id": case.name, "turns": turns}
    units = chat_annotation_inputs(row, case)
    assert "1번째 답입니다" in dict(units[1].sections)["대화_이력"]


def test_두_주석이_같은_등급이면_앵커로_확정한다() -> None:
    assert anchor(4, 4).confirm_grade(MARKERS) == 4


def test_두_주석의_등급이_다르면_확정하지_않는다() -> None:
    assert anchor(4, 3).confirm_grade(MARKERS) is None


def test_확정_제외로_표시된_단위는_같은_등급이어도_확정하지_않는다() -> None:
    assert anchor(4, 4, limit="참조 명제가 없습니다").confirm_grade(MARKERS) is None


def test_이유에_불확실_표시가_있으면_같은_등급이어도_확정하지_않는다() -> None:
    uncertain = anchor(4, 4, reason="담당이 누구인지 불확실합니다")
    assert uncertain.confirm_grade(MARKERS) is None
