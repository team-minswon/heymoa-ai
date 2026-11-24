"""과금되는 명령이 승인 없이 뜨지 않는지 봅니다. 판정자까지 가기 전에 멈춰 돈이 안 듭니다."""

import argparse
from pathlib import Path

import pytest

from benchmarks.cassette.calls import GatewayFreeCalls
from benchmarks.cli import main
from benchmarks.commands.grade import grade_exit_code
from benchmarks.commands.judging import with_judge_model
from benchmarks.grading.claims.sampling import EVERY_CASE, ClaimSampling
from benchmarks.grading.run import GradingOutcome
from benchmarks.settings import DEFAULT_SETTINGS, BenchmarkEnv, JudgeSource, load_settings
from benchmarks.storage.errors import StorageError
from tests.paths import DATASETS
from tests.unit.benchmarks.report.folders import make_folder


def _grade_args(tmp_path: Path) -> list[str]:
    folder = str(tmp_path / "없는-폴더")
    ledger = str(tmp_path / "ledger.jsonl")
    return ["grade", folder, "--max-usd", "1", "--ledger", ledger]


def _grade(tmp_path: Path, *extra: str) -> int:
    return main([*_grade_args(tmp_path), *extra])


def test_승인_없이_채점은_안_뜬다(tmp_path: Path) -> None:
    assert _grade(tmp_path) == 2


def test_codex_판정자는_과금_승인_없이_채점한다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[object] = []

    async def judged(*args: object, **kwargs: object) -> GradingOutcome:
        seen.append(kwargs["calls"])
        return GradingOutcome(graded=1, missing=0, stopped_by="")

    monkeypatch.setattr("benchmarks.commands.grade.grade_folder", judged)
    monkeypatch.setattr("benchmarks.commands.grade.upload_judged", lambda *args: args[-1])
    main(["grade", str(tmp_path / "result"), "--judge-source", "codex"], env=_LOCAL)
    assert [type(calls) for calls in seen] == [GatewayFreeCalls]


def _sampling_of(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, *extra: str) -> object:
    seen: list[object] = []

    async def judged(*args: object, **kwargs: object) -> GradingOutcome:
        seen.append(kwargs["claim_sampling"])
        return GradingOutcome(graded=1, missing=0, stopped_by="")

    monkeypatch.setattr("benchmarks.commands.grade.grade_folder", judged)
    monkeypatch.setattr("benchmarks.commands.grade.upload_judged", lambda *args: args[-1])
    main(["grade", str(tmp_path / "result"), "--replay", *extra], env=_LOCAL)
    return seen[0]


def test_등급만_채점은_주장_판정_케이스를_0_으로_넘긴다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _sampling_of(monkeypatch, tmp_path, "--grades-only") == ClaimSampling(cases=0)


def test_주장_판정_표본은_케이스_수와_시드를_넘긴다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    extra = ("--claims-sample", "3", "--claims-seed", "7")
    assert _sampling_of(monkeypatch, tmp_path, *extra) == ClaimSampling(cases=3, seed=7)


def test_옵션이_없으면_모든_케이스의_주장을_판정한다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _sampling_of(monkeypatch, tmp_path) == EVERY_CASE


def test_등급만과_주장_표본은_같이_줄_수_없다(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        main(["grade", str(tmp_path), "--replay", "--grades-only", "--claims-sample", "2"])


def test_단가표에_없는_판정자_모델이면_채점이_안_뜬다(tmp_path: Path) -> None:
    assert _grade(tmp_path, "--paid", "--judge-model", "없는/모델") == 2


@pytest.mark.parametrize("command", ["grade", "verify-judge"])
def test_깨진_단가표는_traceback_대신_exit_2(tmp_path: Path, command: str) -> None:
    folder = str(tmp_path / "없는-폴더")
    pricing = tmp_path / "pricing.yml"
    pricing.write_text("[", encoding="utf-8")
    args = [
        command,
        folder,
        "--paid",
        "--max-usd",
        "1",
        "--pricing",
        str(pricing),
        "--ledger",
        str(tmp_path / "ledger.jsonl"),
    ]
    assert main(args, env=_LOCAL) == 2


def test_설정_파일의_판정자_모델을_기본값으로_쓴다(tmp_path: Path) -> None:
    """설정의 판정자가 단가표에 없으면 판정자를 부르기 전에 막혀야 설정이 쓰인 것입니다."""
    settings = tmp_path / "settings.yml"
    text = DEFAULT_SETTINGS.read_text(encoding="utf-8")
    settings.write_text(
        text.replace(load_settings(DEFAULT_SETTINGS).judge.model, "없는/모델"), encoding="utf-8"
    )
    assert main(["--settings", str(settings), *_grade_args(tmp_path), "--paid"]) == 2


def test_깨진_실험_정의는_채점에서_traceback_대신_exit_2(tmp_path: Path) -> None:
    folder = tmp_path / "result"
    folder.mkdir()
    (folder / "judge-cassettes").mkdir()
    (folder / "definition.yaml").write_text("[", encoding="utf-8")
    assert main(["grade", str(folder), "--replay"], env=_LOCAL) == 2


def test_기준선_보관소_실패는_채점에서_traceback_대신_exit_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fail(*args: object, **kwargs: object) -> GradingOutcome:
        raise StorageError("기준선을 받지 못했습니다")

    monkeypatch.setattr("benchmarks.commands.grade.grade_folder", fail)
    assert main(["grade", str(tmp_path / "result"), "--replay"], env=_LOCAL) == 2


def test_판정한_단위가_없으면_채점은_실패로_끝난다() -> None:
    assert grade_exit_code(GradingOutcome(graded=0, missing=18, stopped_by="")) == 1


def test_결측이_일부면_채점은_성공으로_끝난다() -> None:
    assert grade_exit_code(GradingOutcome(graded=17, missing=1, stopped_by="")) == 0


def test_판정_대상이_없어도_채점은_실패로_끝난다() -> None:
    assert grade_exit_code(GradingOutcome(graded=0, missing=0, stopped_by="")) == 1


def test_보고서를_못_만들면_같은_이름의_앞_보고서를_지운다(tmp_path: Path) -> None:
    baseline = make_folder(tmp_path, "e1", mode="replay")
    candidate = make_folder(tmp_path, "e2", mode="record")
    stale = candidate / f"report-{baseline.name}.md"
    stale.write_text("앞 보고서", encoding="utf-8")
    main(["report", str(baseline), str(candidate), "--datasets", str(DATASETS)])
    assert not stale.exists()


_LOCAL = BenchmarkEnv(_env_file=None, results_bucket="")
"""원격 보관을 끈 기계 값입니다. 막히지 않은 명령이 AWS 에 붙지 않게 합니다."""


def test_없는_실험_정의는_traceback_대신_exit_2(tmp_path: Path) -> None:
    assert main(["run", str(tmp_path / "missing.yml")], env=_LOCAL) == 2


@pytest.mark.parametrize("command", ["report", "publish"])
def test_깨진_notes는_traceback_대신_exit_2(tmp_path: Path, command: str) -> None:
    notes = tmp_path / "notes.yml"
    notes.write_text("[", encoding="utf-8")
    folder = tmp_path / "result"
    assert main([command, str(folder), "--notes", str(notes)], env=_LOCAL) == 2


def _verify_args(tmp_path: Path) -> list[str]:
    folder = str(tmp_path / "없는-폴더")
    ledger = str(tmp_path / "ledger.jsonl")
    return ["verify-judge", folder, "--max-usd", "1", "--ledger", ledger]


def test_승인_없이_판정자_검증은_안_뜬다(tmp_path: Path) -> None:
    assert main(_verify_args(tmp_path), env=_LOCAL) == 2


def test_단가표에_없는_앵커_주석_모델이면_판정자_검증이_안_뜬다(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """두 주석 모델 모두 값을 매길 수 있어야 과금 검증이 뜹니다. 판정자 단가만으로는 부족합니다."""
    annotator = load_settings(DEFAULT_SETTINGS).annotation.models[1]
    settings = tmp_path / "settings.yml"
    text = DEFAULT_SETTINGS.read_text(encoding="utf-8")
    settings.write_text(text.replace(annotator, "anthropic/없는-모델"), encoding="utf-8")
    code = main(["--settings", str(settings), *_verify_args(tmp_path), "--paid"], env=_LOCAL)
    assert (code, "anthropic/없는-모델" in capsys.readouterr().out) == (2, True)


def test_codex_판정자는_녹음_재생_채점을_거절한다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Codex 판정자는 녹음을 지나지 않아 `--replay` 가 재생 대신 Codex 를 새로 부르게 됩니다."""
    seen: list[object] = []

    async def judged(*args: object, **kwargs: object) -> GradingOutcome:
        seen.append(kwargs["calls"])
        return GradingOutcome(graded=1, missing=0, stopped_by="")

    monkeypatch.setattr("benchmarks.commands.grade.grade_folder", judged)
    folder = str(tmp_path / "result")
    code = main(["grade", folder, "--replay", "--judge-source", "codex"], env=_LOCAL)
    assert (code, seen) == (2, [])


def test_codex_판정자에_앵커를_주면_과금_승인_없이_검증한다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[object] = []

    async def verified(*args: object, **kwargs: object) -> object:
        seen.append(kwargs["budget"])
        raise ValueError("검증까지 왔습니다")

    monkeypatch.setattr("benchmarks.commands.verify.verify_judge", verified)
    anchors = str(tmp_path / "anchors.jsonl")
    folder = str(tmp_path / "result")
    args = ["verify-judge", folder, "--judge-source", "codex", "--anchors", anchors]
    main(args, env=_LOCAL)
    assert seen == [None]


def test_codex_판정자와_같은_계열의_주석_모델로는_앵커를_만들지_않는다(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """기본 설정의 주석 모델 하나가 OpenAI 라 Codex 판정자가 제 계열이 매긴 앵커를 재현하게 됩니다."""
    args = [*_verify_args(tmp_path), "--paid", "--judge-source", "codex"]
    code = main(args, env=_LOCAL)
    assert (code, "앵커 주석 모델" in capsys.readouterr().out) == (2, True)


def test_결정_판정자는_결정_모델을_안_주면_채점_전에_멈춘다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """설정의 판정자(채팅 모델)로 결정 API 를 부르면 단위마다 결측이 쌓입니다."""
    seen: list[object] = []

    async def judged(*args: object, **kwargs: object) -> GradingOutcome:
        seen.append(kwargs["calls"])
        return GradingOutcome(graded=1, missing=0, stopped_by="")

    monkeypatch.setattr("benchmarks.commands.grade.grade_folder", judged)
    code = main([*_grade_args(tmp_path), "--paid", "--judge-source", "decisions"], env=_LOCAL)
    assert (code, seen) == (2, [])


def test_결정_판정자는_게이트웨이_키가_없으면_채점_전에_멈춘다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """키 없이 나가면 거절 응답에 사용량이 없어 그 실험 이름의 원장이 막힙니다."""
    seen: list[object] = []

    async def judged(*args: object, **kwargs: object) -> GradingOutcome:
        seen.append(kwargs["calls"])
        return GradingOutcome(graded=1, missing=0, stopped_by="")

    monkeypatch.setattr("benchmarks.commands.grade.grade_folder", judged)
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setenv("GATEWAY_BASE_URL", "https://gateway.test/api/v1")
    args = ["--paid", "--judge-source", "decisions", "--judge-model", "typesafe/jev-1.14"]
    code = main([*_grade_args(tmp_path), *args], env=_LOCAL)
    assert (code, seen) == (2, [])


def test_설정이_결정_출처면_설정의_결정_모델로_채점한다() -> None:
    settings = load_settings(DEFAULT_SETTINGS)
    judge = settings.judge.model_copy(update={"model": "typesafe/jev-1.14"})
    settings = settings.model_copy(update={"judge_source": JudgeSource.DECISIONS, "judge": judge})
    args = argparse.Namespace(judge_source=JudgeSource.DECISIONS, judge_model=None)
    assert with_judge_model(args, settings).judge.model == "typesafe/jev-1.14"
