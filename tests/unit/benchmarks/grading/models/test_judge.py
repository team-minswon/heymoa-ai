import httpx
import pytest

from benchmarks.grading.models.client import build_judge_model
from benchmarks.grading.models.judge import Judge, JudgeError, Subject, render_system
from benchmarks.grading.models.rubric import FixTag, Judgment, load_rubric, load_scale
from tests.unit.benchmarks.gateway import ToolCallGateway

RUBRIC = load_rubric("analysis-item")
SUBJECT = Subject("overview-0", "[1] 민수: 배포는 금요일에 합니다.", "[개요] 배포는 금요일에 한다")


def _judge(gateway: ToolCallGateway) -> Judge:
    model = build_judge_model(
        "google/gemini-2.5-flash",
        "sk-test",
        "http://gateway.test/v1",
        timeout_seconds=5.0,
        max_retries=0,
        http_async_client=httpx.AsyncClient(transport=gateway),
    )
    return Judge(model, RUBRIC, load_scale())


async def test_판정을_도구_호출로_받는다() -> None:
    gateway = ToolCallGateway({"grade": 4, "fix_tag": "표현", "reason": "문장만 다듬으면 됩니다"})
    judgment = await _judge(gateway).grade(SUBJECT)
    assert (judgment.grade, judgment.fix_tag) == (4, FixTag.WORDING)


async def test_형식이_틀린_답은_판정자_오류다() -> None:
    gateway = ToolCallGateway({"fix_tag": "표현", "reason": "등급이 빠졌습니다"})
    with pytest.raises(JudgeError):
        await _judge(gateway).grade(SUBJECT)


async def test_판정할_산출이_지시와_함께_나간다() -> None:
    gateway = ToolCallGateway({"grade": 5, "fix_tag": "없음", "reason": "그대로 씁니다"})
    await _judge(gateway).grade(SUBJECT)
    assert SUBJECT.output in str(gateway.requests[0]["messages"])


def test_지시에_자리_기준선이_실린다() -> None:
    assert RUBRIC.grades[3] in render_system(RUBRIC, load_scale())


async def test_범위_밖_등급은_판정자_오류다() -> None:
    gateway = ToolCallGateway({"grade": 6, "fix_tag": "없음", "reason": "등급 틀 밖입니다"})
    with pytest.raises(JudgeError):
        await _judge(gateway).grade(SUBJECT)


def test_등급은_정수_enum_으로_안_나간다() -> None:
    assert "enum" not in Judgment.model_json_schema()["properties"]["grade"]
