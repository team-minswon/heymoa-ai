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
from benchmarks.grading.models.judge import Subject
from benchmarks.grading.models.judge_text import load_judge_text
from benchmarks.grading.models.rubric import Judgment, load_rubric
from benchmarks.settings import JudgeSettings
from heymoa.domain.value_objects.language import Language

MODEL = "typesafe/jev-1.14"
SUBJECT = Subject("u1", "## 전사\n철수: 금요일까지 낼게요.", "철수가 금요일까지 보고서를 낸다.")
PRICING = Pricing(
    as_of="2026-11-20",
    source_url="https://example.test/pricing",
    rates={MODEL: ModelRate(Decimal("0.042"), Decimal("0.042"), Decimal(0), Decimal(0))},
    fingerprint="f" * 64,
)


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


@pytest.fixture(autouse=True)
def _gateway_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GATEWAY_BASE_URL", "https://gateway.test/api/v1")


class _Gateway:
    def __init__(self, body: dict[str, Any]) -> None:
        self.body = body
        self.requests: list[httpx.Request] = []

    def __call__(self) -> httpx.AsyncBaseTransport:
        return httpx.MockTransport(self._reply)

    def _reply(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(200, json=self.body)


def _meter(tmp_path: Path, *, billed: bool = True) -> Meter:
    budget = Budget(Decimal(1), PRICING, Ledger(tmp_path / "ledger.jsonl")) if billed else None
    return Meter("exp-a", sequence=1, budget=budget)


async def _grade_twice(
    tmp_path: Path,
    gateway: _Gateway,
    mode: Mode,
    meter: Meter,
    language: Language = Language.KO,
) -> list[Judgment]:
    judgments = []
    calls = calls_for(mode, gateway)
    async with open_judge_http(tmp_path / "cassettes", meter, calls, Touched()) as client:
        judge = build_decisions_judge(
            client,
            JudgeSettings(model=MODEL, timeout_seconds=5),
            load_rubric("meeting-summary", language),
            load_judge_text(language),
        )
        for _ in range(2):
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
