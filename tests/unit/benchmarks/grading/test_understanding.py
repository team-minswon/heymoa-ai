"""핵심 이해 판정이 회의마다 두 계열의 답을 받아 `understanding.jsonl` 에 남기고, 못 받은 답을 빠짐으로 세는가."""

import json
from pathlib import Path
from typing import Any

import pytest

import benchmarks.grading.run as grading_run
from benchmarks.experiment.recording import ExperimentFolder, Row
from benchmarks.grading.models.families import Family
from benchmarks.grading.understanding import UnderstandingOutcome, judge_folder_understanding
from tests.unit.benchmarks.gateway import ToolRouteGateway
from tests.unit.benchmarks.grading.claims.fixtures.judged import (
    grade_recorded,
    reference_answers,
    summary_folder,
    tiny_datasets,
)
from tests.unit.benchmarks.meeting.checks.rows import ACTION, CASE, DECISION, row, section, summary

_CASES = {"01-deploy-execution": CASE}


def _summary_row(*, sections: int = 1) -> Row:
    listed = [section(1, DECISION) | {"summary": "배포는 스테이징부터."}]
    value = summary(listed[:sections], headline="배포 범위") | {"abstract": "스테이징만 자동화."}
    return row(summary_result=value) | {"condition": "baseline"}


class _Asked:
    """계열과 물음 종류마다 정한 답을 냅니다. 받은 물음을 남깁니다."""

    def __init__(self, meeting: Any = None, agenda: Any = None, broken: Family | None = None):
        self.meeting = meeting or {"core": "c", "grade": "4", "obscured": False, "reason": "r"}
        self.agenda = agenda or {
            "agendas": [{"agenda": "A1", "core": "c", "grade": "5", "reason": "r"}]
        }
        self.broken = broken
        self.asked: list[tuple[Family, str]] = []

    async def __call__(
        self, family: Family, system: str, human: str, schema: dict[str, Any]
    ) -> Any:
        self.asked.append((family, human))
        if family is self.broken:
            raise RuntimeError("구독 호출 실패")
        return self.agenda if "agendas" in schema["properties"] else self.meeting


async def _judge(tmp_path: Path, rows: list[Row], ask: _Asked) -> list[dict[str, Any]]:
    await judge_folder_understanding(tmp_path, rows, _CASES, ask)
    text = ExperimentFolder(tmp_path).understanding.read_text("utf-8")
    return [json.loads(line) for line in text.splitlines()]


async def test_회의마다_두_계열의_회의_등급을_남긴다(tmp_path: Path) -> None:
    (line,) = await _judge(tmp_path, [_summary_row()], _Asked())
    assert {f: line[f]["meeting"]["grade"] for f in ("sol", "sonnet")} == {"sol": 4, "sonnet": 4}


async def test_안건마다_등급을_남긴다(tmp_path: Path) -> None:
    (line,) = await _judge(tmp_path, [_summary_row()], _Asked())
    assert [a["grade"] for a in line["sol"]["agendas"]] == [5]


async def test_회의_물음은_헤드라인_정리_명제_전사를_싣는다(tmp_path: Path) -> None:
    ask = _Asked()
    await _judge(tmp_path, [_summary_row()], ask)
    meeting = next(human for _, human in ask.asked if "[Text to evaluate]" in human)
    assert all(
        part in meeting
        for part in (
            "Headline: 배포 범위\n\n[Top panel]\n스테이징만 자동화.",
            "- (DECISION) GitHub Actions를 스테이징에만 도입합니다.",
            "#1 민형: GitHub Actions는",
        )
    )


async def test_안건_물음은_그_안건의_명제_카드만_싣는다(tmp_path: Path) -> None:
    ask = _Asked()
    await _judge(tmp_path, [_summary_row()], ask)
    agenda = next(human for _, human in ask.asked if "[Proposal cards]" in human)
    assert ("## A1. 안건 1\nAgenda summary: 배포는 스테이징부터." in agenda, ACTION in agenda) == (
        True,
        False,
    )


async def test_등급이_범위_밖이면_그_답은_빠짐이다(tmp_path: Path) -> None:
    broken = {"core": "c", "grade": "7", "obscured": False, "reason": "r"}
    (line,) = await _judge(tmp_path, [_summary_row()], _Asked(meeting=broken))
    assert (line["sol"]["meeting"], line["missing"]) == (None, 2)


async def test_안건을_빠뜨린_답은_빠짐이다(tmp_path: Path) -> None:
    (line,) = await _judge(tmp_path, [_summary_row()], _Asked(agenda={"agendas": []}))
    assert (line["sonnet"]["agendas"], line["missing"]) == (None, 2)


async def test_한_안건을_두_번_매긴_답은_빠짐이다(tmp_path: Path) -> None:
    twice = {"agenda": "A1", "core": "c", "grade": "5", "reason": "r"}
    (line,) = await _judge(tmp_path, [_summary_row()], _Asked(agenda={"agendas": [twice, twice]}))
    assert line["sol"]["agendas"] is None


async def test_한_계열의_호출이_터져도_다른_계열의_답은_남는다(tmp_path: Path) -> None:
    (line,) = await _judge(tmp_path, [_summary_row()], _Asked(broken=Family.SONNET))
    assert (line["sol"]["meeting"]["grade"], line["sonnet"]["meeting"], line["missing"]) == (
        4,
        None,
        2,
    )


async def test_요약이_없는_줄은_판정하지_않는다(tmp_path: Path) -> None:
    lines = await _judge(tmp_path, [row() | {"condition": "baseline"}], _Asked())
    assert lines == []


async def test_안건이_없으면_안건_물음을_부르지_않고_빠짐도_아니다(tmp_path: Path) -> None:
    ask = _Asked()
    (line,) = await _judge(tmp_path, [_summary_row(sections=0)], ask)
    assert (line["sol"]["agendas"], line["missing"], len(ask.asked)) == ([], 0, 2)


async def test_케이스를_못_찾은_줄도_그_줄만_빠짐으로_남긴다(tmp_path: Path) -> None:
    lost = _summary_row() | {"case_id": "없는-회의"}
    lines = await _judge(tmp_path, [lost, _summary_row()], _Asked())
    assert [(line.get("error"), line["missing"]) for line in lines] == [("KeyError", 4), (None, 0)]


class _Families:
    """구독 두 계열 대역입니다. 핵심 이해 물음에 늘 같은 답을 냅니다."""

    def __init__(self, *_: object) -> None:
        pass

    async def ask(self, family: object, system: str, human: str, schema: dict[str, Any]) -> Any:
        if "agendas" in schema["properties"]:
            return {"agendas": [{"agenda": "A1", "core": "c", "grade": "4", "reason": "r"}]}
        return {"core": "c", "grade": "4", "obscured": False, "reason": "r"}


async def test_영어_회의_요약_채점은_핵심_이해를_남긴다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(grading_run, "SubscriptionFamilies", _Families)
    folder = summary_folder(tmp_path, language="en")
    outcome = await grade_recorded(
        tmp_path, folder, tiny_datasets(tmp_path), ToolRouteGateway(reference_answers())
    )
    assert (outcome.understanding, ExperimentFolder(folder).understanding.is_file()) == (
        UnderstandingOutcome(1, 0),
        True,
    )


async def test_한국어_회의_요약_채점은_핵심_이해를_부르지_않는다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(grading_run, "SubscriptionFamilies", _Families)
    folder = summary_folder(tmp_path)
    await grade_recorded(
        tmp_path, folder, tiny_datasets(tmp_path), ToolRouteGateway(reference_answers())
    )
    assert ExperimentFolder(folder).understanding.exists() is False
