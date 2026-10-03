import json
from dataclasses import replace
from datetime import date
from pathlib import Path

import yaml

from benchmarks.experiment.definition import Condition, Experiment
from benchmarks.experiment.manifest import (
    ExperimentRecord,
    policy_hash,
    prompt_hashes,
    prompt_sources,
)
from benchmarks.experiment.recording import ExperimentFolder, folder_name, next_sequence
from heymoa.infrastructure.policies.loading import load_policies
from tests.paths import ROOT

EXAMPLE = ROOT / "benchmarks" / "experiment" / "examples" / "live-prompt.yaml"
EXPERIMENT = Experiment.model_validate(yaml.safe_load(EXAMPLE.read_text(encoding="utf-8")))


def _record(**overrides: object) -> ExperimentRecord:
    base = {
        "run": EXPERIMENT.name,
        "sequence": 1,
        "kind": EXPERIMENT.kind.value,
        "workflow": EXPERIMENT.workflow.value,
        "variable": EXPERIMENT.variable.value,
        "dataset": EXPERIMENT.dataset,
        "mode": EXPERIMENT.mode.value,
        "expected": 2,
    }
    return ExperimentRecord(**(base | overrides))  # type: ignore[arg-type]


def test_쓰고_되읽으면_같다(tmp_path: Path) -> None:
    written = _record(actual=2, finished_at="2026-01-01T00:00:00+00:00")
    written.write(tmp_path)
    assert ExperimentRecord.read(tmp_path) == written


def test_지운_candidate_칸이_남은_옛_기록을_읽는다(tmp_path: Path) -> None:
    written = _record(actual=2)
    written.write(tmp_path)
    manifest = ExperimentFolder(tmp_path).manifest
    saved = json.loads(manifest.read_text(encoding="utf-8"))
    saved |= {"candidate_binding": None, "runtime_binding_sha256": "0" * 64}
    manifest.write_text(json.dumps(saved), encoding="utf-8")
    assert ExperimentRecord.read(tmp_path) == written


def test_기대만큼_나오고_끝나야_통과다() -> None:
    assert _record(actual=2, finished_at="2026-01-01T00:00:00+00:00").ok


def test_안_끝났으면_통과가_아니다() -> None:
    assert not _record(actual=2).ok


def test_모자라게_나왔으면_통과가_아니다() -> None:
    assert not _record(actual=1, finished_at="2026-01-01T00:00:00+00:00").ok


def test_실패가_있으면_통과가_아니다() -> None:
    assert not _record(actual=2, failed=1, finished_at="2026-01-01T00:00:00+00:00").ok


def test_적은_것을_그대로_되읽는다(tmp_path: Path) -> None:
    written = _record(actual=2, failed=1)
    written.write(tmp_path)
    assert ExperimentRecord.read(tmp_path) == written


def test_정책이_다르면_해시도_다르다() -> None:
    """배포 파일이 아니라 주입한 값을 셉니다. 파일을 세면 값을 바꿔 넣은 실험이
    배포와 같은 지문을 갖습니다."""
    deployed = load_policies()
    changed = replace(
        deployed, gateway=deployed.gateway.model_copy(update={"request_timeout_seconds": 999.0})
    )
    assert policy_hash(changed) != policy_hash(deployed)


def test_프롬프트를_키마다_따로_센다() -> None:
    hashes = prompt_hashes(load_policies().prompt_fallbacks)
    assert len(hashes) == len(load_policies().prompt_fallbacks)


def test_프롬프트_원천은_파일과_인라인과_정책_기본값을_가른다() -> None:
    condition = Condition(
        name="candidate",
        overrides={"prompt_fallbacks.b": "인라인 지시"},
        prompts={"a": "prompts/a.md"},
    )
    assert prompt_sources(condition, ("a", "b", "c")) == {
        "a": "file:prompts/a.md",
        "b": "inline",
        "c": "policy",
    }


def test_디렉터리_이름에_날짜와_자리가_있다() -> None:
    assert folder_name(EXPERIMENT, 1, date(2026, 9, 10)) == "e001-live-prompt-2026-09-10-live"


def test_정의를_스냅숏으로_남긴다(tmp_path: Path) -> None:
    directory = ExperimentFolder(tmp_path)
    directory.open(EXPERIMENT)
    assert (
        yaml.safe_load((tmp_path / "definition.yaml").read_text(encoding="utf-8"))["name"]
        == EXPERIMENT.name
    )


def test_실패한_케이스도_한_줄을_남긴다(tmp_path: Path) -> None:
    directory = ExperimentFolder(tmp_path)
    directory.open(EXPERIMENT)
    directory.append({"case": "a", "ok": True})
    directory.append({"case": "b", "ok": False, "error": "터짐"})
    assert len(directory.rows()) == 2


def test_채점하지_않은_폴더의_채점_요약은_해당_없음이다(tmp_path: Path) -> None:
    assert ExperimentFolder(tmp_path).read_grading() is None


def test_채점_요약을_폴더에서_읽는다(tmp_path: Path) -> None:
    (tmp_path / "grading.json").write_text('{"judge_model": "m"}', encoding="utf-8")
    assert ExperimentFolder(tmp_path).read_grading() == {"judge_model": "m"}


def test_비교_보고서는_기준선_이름으로_갈린다(tmp_path: Path) -> None:
    assert ExperimentFolder(tmp_path).report("e001") == tmp_path / "report-e001.md"


def test_결과가_없으면_첫_번호다(tmp_path: Path) -> None:
    assert next_sequence(tmp_path) == 1


def test_앞_실험이_있으면_다음_번호다(tmp_path: Path) -> None:
    (tmp_path / "e003-무엇-2026-09-10-analysis").mkdir(parents=True)
    assert next_sequence(tmp_path) == 4


def test_번호가_없는_폴더는_안_센다(tmp_path: Path) -> None:
    (tmp_path / "메모.txt").write_text("x", encoding="utf-8")
    assert next_sequence(tmp_path) == 1


def test_ontology_번호를_잇지_않는다(tmp_path: Path) -> None:
    (tmp_path / "v090-2026-09-02-schema-integrated-v1").mkdir(parents=True)
    assert next_sequence(tmp_path) == 1
