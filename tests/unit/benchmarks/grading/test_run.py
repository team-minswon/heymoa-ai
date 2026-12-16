"""실행 폴더를 채점합니다. 판정자는 도구 호출 대역이라 돈이 안 듭니다."""

import asyncio
import json
import shutil
from collections.abc import Mapping
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml

from benchmarks.budget.ledger import Ledger, LedgerEntry, Role
from benchmarks.budget.meter import Budget
from benchmarks.budget.pricing import load_pricing
from benchmarks.cassette.calls import ReplayedCalls
from benchmarks.cassette.store import Mode
from benchmarks.chat.cases import load_cases
from benchmarks.chat.run import TurnRun
from benchmarks.datasets.card import load_card
from benchmarks.datasets.loading import load_sessions
from benchmarks.experiment.definition import Experiment
from benchmarks.experiment.manifest import ExperimentRecord
from benchmarks.experiment.recording import ExperimentFolder
from benchmarks.grading.grades import GradeLog
from benchmarks.grading.models import rubric
from benchmarks.grading.run import GradingOutcome, grade_experiment, grade_folder, load_graded
from benchmarks.report.comparison.alignment import ReportError
from benchmarks.settings import DEFAULT_SETTINGS, JudgeSource, load_settings
from heymoa.domain.value_objects.language import Language
from tests.paths import DATASETS
from tests.unit.benchmarks.gateway import ToolCallGateway

SETTINGS = load_settings(DEFAULT_SETTINGS)
JUDGE = SETTINGS.judge.model
CASE_ID = "note-refuses-absent"
CASES = load_cases(DATASETS / "samples" / "chatbot-golden-11")
CASE = CASES[CASE_ID]

_PRICING = f"""\
as_of: '2026-09-12'
source_url: https://example.test/pricing
models:
  {JUDGE}:
    input_per_million: '1'
    cached_input_per_million: '0.1'
    output_per_million: '2'
    cache_write_per_million: '1'
"""


def _folder(tmp_path: Path, *, ok: bool = True, case_id: str = CASE_ID) -> Path:
    experiment = Experiment.model_validate(
        {
            "name": "chat-probe",
            "kind": "probe",
            "workflow": "chat",
            "variable": "prompt",
            "dataset": "chatbot-golden-11",
            "conditions": [{"name": "baseline"}],
        }
    )
    folder = tmp_path / "e001"
    directory = ExperimentFolder(folder)
    directory.open(experiment)
    turns = [
        asdict(TurnRun("기록에 없습니다", [], [], None, ["근거"])) for _ in CASES[case_id].turns
    ]
    directory.append(
        {"condition": "baseline", "case_id": case_id, "workflow": "chat", "ok": ok, "turns": turns}
    )
    ExperimentRecord(
        "chat-probe", 1, "probe", "chat", "prompt", "chatbot-golden-11", "replay", 1
    ).write(folder)
    assert yaml.safe_load((folder / "definition.yaml").read_text(encoding="utf-8"))
    return folder


def test_분석_기록_폴더도_전사_세션을_케이스로_읽는다(tmp_path: Path) -> None:
    """분석 자리는 이 트리에서 안 돌지만, 병합 전 커밋에서 뜬 기준 기록은 여기서 채점합니다."""
    experiment = Experiment.model_validate(
        {
            "name": "analysis-baseline",
            "kind": "baseline",
            "workflow": "analysis",
            "variable": "prompt",
            "dataset": "synthetic-meetings-2",
            "conditions": [{"name": "baseline"}],
        }
    )
    folder = tmp_path / "e001"
    ExperimentFolder(folder).open(experiment)
    ExperimentRecord(
        "analysis-baseline",
        1,
        "baseline",
        "analysis",
        "prompt",
        "synthetic-meetings-2",
        "replay",
        2,
    ).write(folder)
    sessions = load_sessions(load_card("synthetic-meetings-2", root=DATASETS), root=DATASETS)
    expected = {session.session_id for session in sessions.sessions}
    assert set(load_graded(folder, DATASETS, SETTINGS.grading).cases) == expected


def _budget(tmp_path: Path, cap: str = "1") -> Budget:
    pricing = tmp_path / "pricing.yaml"
    pricing.write_text(_PRICING, encoding="utf-8")
    return Budget(Decimal(cap), load_pricing(pricing), Ledger(tmp_path / "ledger.jsonl"))


async def test_가리킨_기준선_폴더가_없으면_채점_전에_거부한다(tmp_path: Path) -> None:
    experiment = Experiment.model_validate(
        {
            "name": "summary-loss",
            "kind": "comparison",
            "workflow": "summary_loss",
            "variable": "prompt",
            "dataset": "synthetic-meetings-2",
            "conditions": [{"name": "candidate"}],
            "baseline": {"lane": "analysis", "run": "missing", "code_rev": "c4727bc8"},
            "criteria": {
                "question": "손실이 줄었나",
                "metric": "정보 손실률",
                "unit": "주장",
                "decision": "작을수록 낫습니다",
                "n_min": 1,
                "measurable": True,
                "baseline_measured": True,
            },
        }
    )
    folder = tmp_path / "candidate"
    ExperimentFolder(folder).open(experiment)
    ExperimentRecord(
        "summary-loss",
        1,
        "comparison",
        "summary_loss",
        "prompt",
        "synthetic-meetings-2",
        "replay",
        0,
    ).write(folder)
    with pytest.raises(ReportError, match="missing"):
        await grade_folder(
            folder,
            DATASETS,
            settings=SETTINGS,
            budget=None,
            calls=ReplayedCalls(),
        )


async def _grade(tmp_path: Path, folder: Path, budget: Budget) -> None:
    gateway = ToolCallGateway(
        {"grade": 5, "fix_tag": "없음", "reason": "없는 정보를 없다고 했습니다"}
    )
    await grade_experiment(
        folder, DATASETS, settings=SETTINGS, budget=budget, gateway=lambda: gateway
    )


async def _regrade_from_recording(tmp_path: Path) -> tuple[Path, ToolCallGateway]:
    """등급 4 로 녹음해 채점하고, 등급 1 을 내는 판정자를 끼운 채 녹음에서 다시 채점합니다."""
    folder = _folder(tmp_path, case_id="note-multiturn-coref")
    recorded = ToolCallGateway({"grade": 4, "fix_tag": "없음", "reason": "녹음한 판정입니다"})
    await grade_experiment(
        folder, DATASETS, settings=SETTINGS, budget=_budget(tmp_path), gateway=lambda: recorded
    )
    other = ToolCallGateway({"grade": 1, "fix_tag": "없음", "reason": "새로 부른 판정입니다"})
    await grade_experiment(
        folder, DATASETS, settings=SETTINGS, budget=None, mode=Mode.REPLAY, gateway=lambda: other
    )
    return folder, other


async def test_녹음에서_다시_채점하면_같은_등급이_나온다(tmp_path: Path) -> None:
    folder, _ = await _regrade_from_recording(tmp_path)
    assert {record.grade for record in GradeLog(folder).read()} == {4}


async def test_녹음에서_다시_채점하면_판정자를_부르지_않는다(tmp_path: Path) -> None:
    _, other = await _regrade_from_recording(tmp_path)
    assert other.calls == 0


async def test_녹음에서_다시_채점하면_과금_없음으로_남긴다(tmp_path: Path) -> None:
    folder, _ = await _regrade_from_recording(tmp_path)
    summary = json.loads((folder / "grading.json").read_text(encoding="utf-8"))
    assert summary["cap_usd"] == "과금 없음"


async def test_녹음에서_채점했다는_사실을_manifest_에_남긴다(tmp_path: Path) -> None:
    folder, _ = await _regrade_from_recording(tmp_path)
    assert ExperimentRecord.read(folder).judge_mode == "replay"


async def test_녹음한_채점이라는_사실을_manifest_에_남긴다(tmp_path: Path) -> None:
    folder = _folder(tmp_path)
    await _grade(tmp_path, folder, _budget(tmp_path))
    assert ExperimentRecord.read(folder).judge_mode == "record"


async def test_판정자_응답이_밝힌_모델과_provider를_manifest_에_남긴다(tmp_path: Path) -> None:
    folder = _folder(tmp_path)
    await _grade(tmp_path, folder, _budget(tmp_path))
    assert ExperimentRecord.read(folder).judge_served == [{"model": JUDGE, "provider": "Fixed"}]


async def test_턴마다_판정을_남긴다(tmp_path: Path) -> None:
    folder = _folder(tmp_path)
    await _grade(tmp_path, folder, _budget(tmp_path))
    assert len(GradeLog(folder).read()) == len(CASE.turns)


async def test_판정자_비용은_원장의_판정자_자리로_간다(tmp_path: Path) -> None:
    folder = _folder(tmp_path)
    await _grade(tmp_path, folder, _budget(tmp_path))
    ledger = (tmp_path / "ledger.jsonl").read_text(encoding="utf-8")
    assert '"role": "judge"' in ledger


async def test_실패한_케이스는_판정하지_않는다(tmp_path: Path) -> None:
    folder = _folder(tmp_path, ok=False)
    await _grade(tmp_path, folder, _budget(tmp_path))
    assert GradeLog(folder).read() == ()


async def test_판정을_못_한_단위도_등급이_빈_줄로_남는다(tmp_path: Path) -> None:
    """빼면 결측이 분모에서 조용히 사라져 판정자가 터진 실행이 잘한 실행처럼 보입니다."""
    folder = _folder(tmp_path)
    gateway = ToolCallGateway({"grade": 6, "fix_tag": "없음", "reason": "등급 틀 밖입니다"})
    await grade_experiment(
        folder, DATASETS, settings=SETTINGS, budget=_budget(tmp_path), gateway=lambda: gateway
    )
    assert [record.grade for record in GradeLog(folder).read()] == [None] * len(CASE.turns)


async def _grade_exhausted(tmp_path: Path, folder: Path) -> GradingOutcome:
    """채점 이름(`:grade`)의 상한을 이미 다 쓴 원장으로 채점합니다."""
    budget = _budget(tmp_path, cap="0.5")
    budget.ledger.append(
        LedgerEntry("chat-probe:grade", 0, Role.JUDGE, JUDGE, 0, 0, 0, 0, 0, Decimal("0.5"), None)
    )
    return await grade_experiment(
        folder,
        DATASETS,
        settings=SETTINGS,
        budget=budget,
        gateway=lambda: ToolCallGateway({"grade": 5, "fix_tag": "없음", "reason": "x"}),
    )


async def test_채점_상한을_다_쓰면_멈추고_이유를_남긴다(tmp_path: Path) -> None:
    outcome = await _grade_exhausted(tmp_path, _folder(tmp_path))
    assert "상한" in outcome.stopped_by


async def test_채점_상한을_다_써서_멈춘_이유가_채점_기록_파일에_남는다(tmp_path: Path) -> None:
    folder = _folder(tmp_path)
    await _grade_exhausted(tmp_path, folder)
    summary = json.loads((folder / "grading.json").read_text(encoding="utf-8"))
    assert "상한" in summary["stopped_by"]


async def test_다시_채점하면_앞_검증_결과를_지운다(tmp_path: Path) -> None:
    folder = _folder(tmp_path)
    (folder / "verification.json").write_text('{"verified": true}', encoding="utf-8")
    await _grade(tmp_path, folder, _budget(tmp_path))
    assert not (folder / "verification.json").exists()


async def test_채점_상한에_걸린_뒤의_단위도_결측으로_남는다(tmp_path: Path) -> None:
    """빼면 멈춘 채점의 결측이 실제 못 한 단위보다 적게 보입니다."""
    folder = _folder(tmp_path, case_id="note-multiturn-coref")
    await _grade_exhausted(tmp_path, folder)
    assert len(GradeLog(folder).read()) == len(CASES["note-multiturn-coref"].turns)


class _Hangs(httpx.AsyncBaseTransport):
    """요청을 받고 응답을 끝내 안 주는 판정자입니다. 채점을 도중에 취소할 틈을 만듭니다."""

    def __init__(self, received: asyncio.Event) -> None:
        self._received = received

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self._received.set()
        await asyncio.Event().wait()
        raise AssertionError("취소되지 않았습니다")


async def test_다시_채점하다_취소돼도_요약은_이번_실행의_중단을_남긴다(tmp_path: Path) -> None:
    """앞 채점의 요약이 남으면 보고서가 새 등급 옆에 앞 비용과 "멈춤 없음" 을 보입니다."""
    folder = _folder(tmp_path)
    (folder / "grading.json").write_text('{"graded": 9, "stopped_by": ""}', encoding="utf-8")
    received = asyncio.Event()
    task = asyncio.create_task(
        grade_experiment(
            folder,
            DATASETS,
            settings=SETTINGS,
            budget=_budget(tmp_path),
            gateway=lambda: _Hangs(received),
        )
    )
    await received.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    summary = json.loads((folder / "grading.json").read_text(encoding="utf-8"))
    assert summary["stopped_by"].startswith("채점이 끝나기 전에 중단됐습니다")


def _no_gateway() -> httpx.AsyncBaseTransport:
    raise OSError("판정자 연결 풀을 만들지 못했습니다")


async def test_판정자_조립이_실패해도_요약은_이번_실행의_중단을_남긴다(tmp_path: Path) -> None:
    folder = _folder(tmp_path)
    (folder / "grading.json").write_text('{"graded": 9, "stopped_by": ""}', encoding="utf-8")
    with pytest.raises(OSError):
        await grade_experiment(
            folder, DATASETS, settings=SETTINGS, budget=_budget(tmp_path), gateway=_no_gateway
        )
    summary = json.loads((folder / "grading.json").read_text(encoding="utf-8"))
    assert summary["stopped_by"].startswith("채점이 끝나기 전에 중단됐습니다")


async def test_채점이_취소돼도_남은_판정_단위가_결측으로_남는다(tmp_path: Path) -> None:
    """적힌 단위만 세면 취소한 채점의 채택률이 처리한 몇 단위로만 계산되고 결측이 0 으로 보입니다."""
    folder = _folder(tmp_path, case_id="note-multiturn-coref")
    received = asyncio.Event()
    task = asyncio.create_task(
        grade_experiment(
            folder,
            DATASETS,
            settings=SETTINGS,
            budget=_budget(tmp_path),
            gateway=lambda: _Hangs(received),
        )
    )
    await received.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert len(GradeLog(folder).read()) == len(CASES["note-multiturn-coref"].turns)


def _unused_gateway() -> ToolCallGateway:
    return ToolCallGateway({"grade": 1, "fix_tag": "없음", "reason": "불리면 안 됩니다"})


async def _fake_codex(prompt: str, schema: Mapping[str, Any], **_: object) -> str:
    """등급 스키마에는 등급을, 주장 분해 스키마에는 빈 분해를 냅니다."""
    if "grade" in schema["properties"]:
        gates = {gate: "해당 없음" for gate in schema["required"] if gate.endswith("_current")}
        gates |= {gate: "거짓" for gate in schema["required"] if gate.endswith("_undisclosed")}
        return json.dumps({"grade": 5, "fix_tag": "없음", "reason": "맞습니다"} | gates)
    return json.dumps({"claims": [], "empty_reason": "주장이 없습니다"})


async def test_codex_출처면_채점_기록에_codex_모델을_남긴다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("benchmarks.grading.run.run_codex", _fake_codex)
    settings = SETTINGS.model_copy(update={"judge_source": JudgeSource.CODEX})
    folder = _folder(tmp_path)
    await grade_experiment(
        folder, DATASETS, settings=settings, budget=_budget(tmp_path), gateway=_unused_gateway
    )
    grading = ExperimentFolder(folder).read_grading()
    assert grading is not None and grading["judge_model"] == settings.codex_judge.model


async def test_codex_출처면_게이트웨이를_부르지_않는다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("benchmarks.grading.run.run_codex", _fake_codex)
    settings = SETTINGS.model_copy(update={"judge_source": JudgeSource.CODEX})
    gateway = ToolCallGateway({"grade": 1, "fix_tag": "없음", "reason": "불리면 안 됩니다"})
    await grade_experiment(
        _folder(tmp_path),
        DATASETS,
        settings=settings,
        budget=_budget(tmp_path),
        gateway=lambda: gateway,
    )
    assert gateway.requests == []


def _english_folder(tmp_path: Path) -> Path:
    folder = _folder(tmp_path)
    definition = folder / "definition.yaml"
    raw = yaml.safe_load(definition.read_text(encoding="utf-8"))
    definition.write_text(yaml.safe_dump(raw | {"language": "en"}), encoding="utf-8")
    return folder


async def test_영어_실행은_영어_루브릭이_없으면_판정자를_부르지_않는다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """한국어 루브릭으로 물러서면 영어 산출을 한국어 기준선으로 판정한 기록이 남습니다."""
    resources = tmp_path / "resources"
    shutil.copytree(rubric.judge_resources(Language.KO).parent, resources)
    (resources / "en" / "rubrics" / "chat-turn.yaml").unlink()
    monkeypatch.setattr(rubric, "_RESOURCES", resources)
    folder = _english_folder(tmp_path)
    gateway = ToolCallGateway({"grade": 5, "fix_tag": "none", "reason": "Fine."})
    with pytest.raises(FileNotFoundError):
        await grade_experiment(
            folder, DATASETS, settings=SETTINGS, budget=_budget(tmp_path), gateway=lambda: gateway
        )
    assert gateway.calls == 0


def test_언어를_적지_않은_옛_실행_폴더는_한국어로_채점한다(tmp_path: Path) -> None:
    folder = _folder(tmp_path)
    definition = folder / "definition.yaml"
    raw = yaml.safe_load(definition.read_text(encoding="utf-8"))
    definition.write_text(yaml.safe_dump({k: v for k, v in raw.items() if k != "language"}))
    manifest = folder / "manifest.json"
    saved = json.loads(manifest.read_text(encoding="utf-8"))
    manifest.write_text(json.dumps({k: v for k, v in saved.items() if k != "language"}))
    assert load_graded(folder, DATASETS, SETTINGS.grading).experiment.language == "ko"
