"""채점이 자리의 규칙 층을 돌려 `rule-checks.jsonl` 에 남기는지 봅니다. 판정자를 부르지 않습니다."""

import json
from dataclasses import asdict
from pathlib import Path

from benchmarks.cassette.calls import ReplayedCalls
from benchmarks.chat.cases import build_case
from benchmarks.chat.run import TurnRun
from benchmarks.cli import main
from benchmarks.experiment.definition import Workflow
from benchmarks.experiment.recording import ExperimentFolder
from benchmarks.grading.grades import RuleCheckLog
from benchmarks.grading.rule_checks import Verdict
from benchmarks.grading.run import grade_folder
from benchmarks.grading.seats import load_rule_layer
from benchmarks.settings import DEFAULT_SETTINGS, BenchmarkEnv, load_settings
from heymoa.domain.value_objects.language import Language
from tests.paths import DATASETS
from tests.unit.benchmarks.grading.recorded import recorded_folder
from tests.unit.benchmarks.meeting.checks.rows import DECISION, row, section, summary

SETTINGS = load_settings(DEFAULT_SETTINGS)
MEETING = "synthetic-meeting-proposal-cases-22"
PROJECT = "synthetic-meeting-project-relation-cases-26"
_LOCAL = BenchmarkEnv(_env_file=None, results_bucket="")


def _summary_row() -> dict[str, object]:
    return row(summary_result=summary([section(1, DECISION)], mentioned=(DECISION,)))


async def _replay(folder: Path) -> None:
    """녹음이 빈 폴더로 재생 채점합니다. 판정자 답은 모두 녹음에 없습니다."""
    ExperimentFolder(folder).judge_cassettes.mkdir()
    await grade_folder(folder, DATASETS, settings=SETTINGS, budget=None, calls=ReplayedCalls())


async def test_재생_채점도_규칙_층_판정을_남긴다(tmp_path: Path) -> None:
    folder = recorded_folder(tmp_path, "meeting_summary", MEETING, [_summary_row()])
    await _replay(folder)
    assert RuleCheckLog(folder).read()


async def test_재생_채점은_판정자_호출을_세지_않는다(tmp_path: Path) -> None:
    folder = recorded_folder(tmp_path, "meeting_summary", MEETING, [_summary_row()])
    await _replay(folder)
    summary = json.loads(ExperimentFolder(folder).grading.read_text(encoding="utf-8"))
    assert summary["usage"]["judge"]["calls"] == 0


async def test_규칙_층이_읽지_못한_줄은_미적용으로_남긴다(tmp_path: Path) -> None:
    broken = {"case_id": "01-orbit-price-replaces", "ok": True}
    folder = recorded_folder(tmp_path, "project_relation", PROJECT, [broken])
    await _replay(folder)
    assert [check.verdict for check in RuleCheckLog(folder).read()] == [Verdict.NOT_APPLIED.value]


def test_기대값이_없는_채팅_케이스는_미적용이다() -> None:
    layer = load_rule_layer(Workflow.CHAT, "chatbot-golden-11", DATASETS, Language.KO)
    (check,) = layer({"case_id": "note-refuses-absent", "turns": []}, None)
    assert check.verdict is Verdict.NOT_APPLIED


def test_채팅_규칙_층은_턴마다_정답_회수를_남긴다() -> None:
    layer = load_rule_layer(Workflow.CHAT, "chatbot-golden-11", DATASETS, Language.KO)
    turns = [{"user": "q", "expect": {"must_mention": ["14일"]}}]
    case = build_case({"name": "c", "why": "w", "profile": "workspace", "turns": turns})
    row = {"case_id": "c", "ok": True, "turns": [{"answer": "14일입니다", "failed": None}]}
    found = {(check.rule, check.unit): check.verdict for check in layer(row, case)}
    assert found[("recall", "turn-1")] is Verdict.SATISFIED


def _long_meeting_folder(tmp_path: Path) -> Path:
    answers = ("네 시간 안에 답합니다", "모릅니다")
    turns = [asdict(TurnRun(answer, [], [], None, [])) for answer in answers]
    row = {"case_id": "long-deep-first-response", "ok": True, "turns": turns}
    return recorded_folder(tmp_path, "chat", "synthetic-long-meeting-cases-24", [row])


def test_규칙_층만_다시_돌리면_판정자_없이_정답_회수를_남긴다(tmp_path: Path) -> None:
    folder = _long_meeting_folder(tmp_path)
    main(["rules", str(folder), "--datasets", str(DATASETS)], env=_LOCAL)
    found = {(r.rule, r.unit): r.verdict for r in RuleCheckLog(folder).read()}
    assert (found[("recall", "turn-1")], found[("recall", "turn-2")]) == ("satisfied", "violation")


def test_규칙_층만_다시_돌려도_등급은_건드리지_않는다(tmp_path: Path) -> None:
    folder = _long_meeting_folder(tmp_path)
    ExperimentFolder(folder).grades.write_text("등급\n", encoding="utf-8")
    main(["rules", str(folder), "--datasets", str(DATASETS)], env=_LOCAL)
    assert ExperimentFolder(folder).grades.read_text(encoding="utf-8") == "등급\n"
