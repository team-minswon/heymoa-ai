"""결정 모델 판정자가 답을 등급으로 옮기고 계측·녹음을 그대로 지나는가. 게이트웨이는 대역입니다."""

import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest

from benchmarks.budget.ledger import Ledger
from benchmarks.budget.meter import Budget, BudgetExhaustedError, Meter
from benchmarks.budget.pricing import ModelRate, Pricing
from benchmarks.cassette.calls import calls_for
from benchmarks.cassette.store import Mode
from benchmarks.cassette.transport import Touched
from benchmarks.grading.models.client import open_judge_http
from benchmarks.grading.models.decisions import build_decisions_judge
from benchmarks.grading.models.judge import JudgeError, Subject
from benchmarks.grading.models.judge_text import load_judge_text
from benchmarks.grading.models.rubric import Judgment, load_rubric
from benchmarks.settings import JudgeSettings
from heymoa.domain.value_objects.language import Language
from heymoa.infrastructure.config.settings import LlmSettings

MODEL = "typesafe/jev-1.14"
SUBJECT = Subject("u1", "## 전사\n철수: 금요일까지 낼게요.", "철수가 금요일까지 보고서를 낸다.")
PRICING = Pricing(
    as_of="2026-11-20",
    source_url="https://example.test/pricing",
    rates={MODEL: ModelRate(Decimal("0.042"), Decimal("0.042"), Decimal(0), Decimal(0))},
    fingerprint="f" * 64,
)
GATEWAY = LlmSettings(LLM_API_KEY="k", GATEWAY_BASE_URL="https://gateway.test/api/v1")


def _answer(score: float, *, usage: bool = True) -> dict[str, Any]:
    body: dict[str, Any] = {
        "model": MODEL,
        "answers": {
            "grade": {"type": "score", "score": score, "probabilities": {"4": 0.6, "1": 0.4}},
            "fix_tag": {"type": "choice", "choice": "표현"},
        },
    }
    if usage:
        body["usage"] = {"input_tokens": 477, "output_tokens": 0, "cost": 0.00002}
    return body


class _Gateway:
    def __init__(self, body: dict[str, Any] | bytes, status: int = 200) -> None:
        self.body = body
        self.status = status
        self.requests: list[httpx.Request] = []

    def __call__(self) -> httpx.AsyncBaseTransport:
        return httpx.MockTransport(self._reply)

    def _reply(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if isinstance(self.body, bytes):
            return httpx.Response(self.status, content=self.body)
        return httpx.Response(self.status, json=self.body)


def _meter(tmp_path: Path, *, billed: bool = True) -> Meter:
    budget = Budget(Decimal(1), PRICING, Ledger(tmp_path / "ledger.jsonl")) if billed else None
    return Meter("exp-a", sequence=1, budget=budget)


async def _grade_twice(
    tmp_path: Path,
    gateway: _Gateway,
    mode: Mode,
    meter: Meter,
    language: Language = Language.KO,
    times: int = 2,
    rubric: str = "meeting-summary",
    settings: LlmSettings = GATEWAY,
) -> list[Judgment]:
    judgments = []
    calls = calls_for(mode, gateway)
    async with open_judge_http(tmp_path / "cassettes", meter, calls, Touched()) as client:
        judge = build_decisions_judge(
            client,
            settings,
            JudgeSettings(model=MODEL, timeout_seconds=5),
            load_rubric(rubric, language),
            load_judge_text(language),
        )
        for _ in range(times):
            judgments.append(await judge.grade(SUBJECT))
    return judgments


async def test_등급은_가장_높은_확률이_아니라_기대_점수를_반올림한다(tmp_path: Path) -> None:
    """확률은 5 등급에 몰려 있어도 기대 점수 2.6(등급 3.6)이면 4 입니다."""
    judged = await _grade_twice(tmp_path, _Gateway(_answer(2.6)), Mode.RECORD, _meter(tmp_path))
    assert judged[0].grade == 4


async def test_영어_채점의_이유_칸은_영어_문구다(tmp_path: Path) -> None:
    body = _answer(4.0)
    body["answers"]["fix_tag"]["choice"] = load_judge_text(Language.EN).fix_tags["NONE"]
    gateway = _Gateway(body)
    judged = await _grade_twice(tmp_path, gateway, Mode.RECORD, _meter(tmp_path), Language.EN)
    assert judged[0].reason == load_judge_text(Language.EN).decisions_reason


async def test_기준선_다섯_줄을_등급_질문으로_싣는다(tmp_path: Path) -> None:
    gateway = _Gateway(_answer(4.0))
    await _grade_twice(tmp_path, gateway, Mode.RECORD, _meter(tmp_path))
    rubric = load_rubric("meeting-summary")
    sent = json.loads(gateway.requests[0].content)["questions"]["grade"]["criteria"]
    assert sent == [rubric.grades[grade] for grade in range(1, 6)]


async def test_실비를_원장에_적는다(tmp_path: Path) -> None:
    meter = _meter(tmp_path)
    await _grade_twice(tmp_path, _Gateway(_answer(4.0)), Mode.RECORD, meter)
    assert Ledger(tmp_path / "ledger.jsonl").spent_by("exp-a") == Decimal("0.00004")


async def test_사용량_없는_응답_뒤의_요청은_막는다(tmp_path: Path) -> None:
    with pytest.raises(BudgetExhaustedError):
        await _grade_twice(
            tmp_path, _Gateway(_answer(4.0, usage=False)), Mode.RECORD, _meter(tmp_path)
        )


async def test_재생은_게이트웨이로_나가지_않는다(tmp_path: Path) -> None:
    gateway = _Gateway(_answer(4.0))
    await _grade_twice(tmp_path, gateway, Mode.RECORD, _meter(tmp_path))
    recorded = len(gateway.requests)
    await _grade_twice(tmp_path, gateway, Mode.REPLAY, _meter(tmp_path, billed=False))
    assert len(gateway.requests) == recorded


async def _grade_once(answers: dict[str, Any], tmp_path: Path) -> Judgment:
    body = _answer(0.0)
    body["answers"] = answers
    meter = _meter(tmp_path, billed=False)
    return (await _grade_twice(tmp_path, _Gateway(body), Mode.RECORD, meter, times=1))[0]


@pytest.mark.parametrize(("score", "grade"), [(1.5, 3), (2.49, 3)])
async def test_기대_점수의_반은_올리고_반_미만은_내린다(
    tmp_path: Path, score: float, grade: int
) -> None:
    """은행원 반올림(`round`)이면 기대 점수 2.5 가 2 가 됩니다."""
    judged = await _grade_twice(
        tmp_path, _Gateway(_answer(score)), Mode.RECORD, _meter(tmp_path), times=1
    )
    assert judged[0].grade == grade


@pytest.mark.parametrize("score", [-1.0, 5.0, 4.4, -0.4, True, "2"])
async def test_점수가_0에서_4_사이의_수가_아니면_판정_형식이_아니다(
    tmp_path: Path, score: object
) -> None:
    answers = {"grade": {"score": score}, "fix_tag": {"choice": "표현"}}
    with pytest.raises(JudgeError):
        await _grade_once(answers, tmp_path)


async def test_등급_칸이_빠진_답은_판정_형식이_아니다(tmp_path: Path) -> None:
    with pytest.raises(JudgeError):
        await _grade_once({"fix_tag": {"choice": "표현"}}, tmp_path)


async def test_고칠_곳이_선택지_밖_라벨이면_판정_형식이_아니다(tmp_path: Path) -> None:
    answers = {"grade": {"score": 3.0}, "fix_tag": {"choice": "아무거나"}}
    with pytest.raises(JudgeError):
        await _grade_once(answers, tmp_path)


async def test_JSON_이_아닌_응답은_판정_형식이_아니다(tmp_path: Path) -> None:
    gateway = _Gateway(b"<html>bad gateway</html>")
    with pytest.raises(JudgeError):
        await _grade_twice(tmp_path, gateway, Mode.RECORD, _meter(tmp_path, billed=False), times=1)


async def test_게이트웨이_오류_응답은_판정으로_삼지_않고_올린다(tmp_path: Path) -> None:
    """오류 본문에 우연히 답 모양이 있어도 등급으로 세지 않습니다. 단위 결측은 채점 루프가 남깁니다."""
    gateway = _Gateway(_answer(4.0), status=500)
    with pytest.raises(httpx.HTTPStatusError):
        await _grade_twice(tmp_path, gateway, Mode.RECORD, _meter(tmp_path, billed=False), times=1)


async def test_실비가_0인_응답은_원장에_0으로_남는다(tmp_path: Path) -> None:
    """무료 응답을 실비 없음으로 읽으면 토큰 추정이 잔액을 깎습니다."""
    body = _answer(4.0)
    body["usage"]["cost"] = 0
    await _grade_twice(tmp_path, _Gateway(body), Mode.RECORD, _meter(tmp_path), times=1)
    assert Ledger(tmp_path / "ledger.jsonl").spent_by("exp-a") == Decimal(0)


async def test_루브릭이_묻는_칸이_빠진_답은_판정_형식이_아니다(tmp_path: Path) -> None:
    """Codex 판정자는 스키마에서 이 칸을 필수로 받습니다. 빠진 채 통과하면 그 칸이 해당 없음처럼 집계됩니다."""
    body = _answer(4.0)
    body["answers"]["fix_tag"]["choice"] = "없음"
    gateway = _Gateway(body)
    meter = _meter(tmp_path, billed=False)
    with pytest.raises(JudgeError):
        await _grade_twice(tmp_path, gateway, Mode.RECORD, meter, times=1, rubric="chat-turn")


async def test_게이트웨이_원점의_결정_경로로_키를_싣고_나간다(tmp_path: Path) -> None:
    gateway = _Gateway(_answer(4.0))
    await _grade_twice(tmp_path, gateway, Mode.RECORD, _meter(tmp_path), times=1)
    sent = gateway.requests[0]
    assert (str(sent.url), sent.headers["Authorization"]) == (
        "https://gateway.test/api/alpha/decisions",
        "Bearer k",
    )


async def test_게이트웨이_주소가_없어도_녹음을_재생한다(tmp_path: Path) -> None:
    gateway = _Gateway(_answer(4.0))
    await _grade_twice(tmp_path, gateway, Mode.RECORD, _meter(tmp_path), times=1)
    unset = LlmSettings(LLM_API_KEY="", GATEWAY_BASE_URL="")
    meter = _meter(tmp_path, billed=False)
    replayed = await _grade_twice(tmp_path, gateway, Mode.REPLAY, meter, times=1, settings=unset)
    assert replayed[0].grade == 5
