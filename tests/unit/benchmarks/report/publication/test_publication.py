import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml

from benchmarks.experiment.recording import ExperimentFolder
from benchmarks.grading.grades import (
    ClaimLog,
    ClaimRecord,
    GradeLog,
    GradeRecord,
    RuleCheckLog,
    RuleCheckRecord,
)
from benchmarks.report.comparison.compare import Line, ReportError, compare
from benchmarks.report.measures.measure import Measure
from benchmarks.report.publication.contents import Publication, Sources
from benchmarks.report.publication.markdown.document import render_publication
from benchmarks.report.publication.reading import build_publication
from benchmarks.report.publication.writing import write_publication
from benchmarks.settings import DEFAULT_SETTINGS, BenchmarkSettings, load_settings
from tests.paths import DATASETS
from tests.unit.benchmarks.report.folders import make_folder

STARTED_AT = "2026-09-12T12:04:05.678901+09:00"


def _settings(minimum_samples: int = 100) -> BenchmarkSettings:
    settings = load_settings(DEFAULT_SETTINGS)
    experiment = settings.experiment.model_copy(update={"minimum_samples": minimum_samples})
    return settings.model_copy(update={"experiment": experiment})


def _folder(
    root: Path,
    name: str,
    *,
    workflow: str = "analysis",
    variable: str = "prompt",
    dataset: str = "synthetic-meetings-2",
    manifest: dict[str, Any] | None = None,
) -> Path:
    """보고서 테스트 폴더에 시작 시각과 manifest 필드를 더합니다."""
    folder = make_folder(
        root, name, workflow=workflow, variable=variable, dataset=dataset, grades=(5, 4, 3)
    )
    path = ExperimentFolder(folder).manifest
    saved = json.loads(path.read_text(encoding="utf-8"))
    saved.update({"started_at": STARTED_AT, **(manifest or {})})
    path.write_text(json.dumps(saved), encoding="utf-8")
    return folder


def _build(
    sources: Sources, notes: dict[str, object] | None = None, **settings: int
) -> Publication:
    return build_publication(
        sources, datasets=DATASETS, notes=notes or {}, settings=_settings(**settings)
    )


def _publish(
    sources: Sources, reports: Path, notes: dict[str, object] | None = None, **settings: int
) -> Path:
    """`publish` 명령과 같은 순서로 모으고 그리고 씁니다."""
    built = _build(sources, notes, **settings)
    return write_publication(built, render_publication(built), reports)


def _report(folder: Path) -> str:
    return (folder / "report.md").read_text(encoding="utf-8")


def test_같은_결과_폴더로_두_번_발행하면_바이트가_같다(tmp_path: Path) -> None:
    candidate = _folder(tmp_path, "e1")
    once = _publish(Sources(candidate), tmp_path / "a")
    twice = _publish(Sources(candidate), tmp_path / "b")
    assert (once / "report.md").read_bytes() == (twice / "report.md").read_bytes()


def test_lane_아래_UTC_시작_시각과_실험_이름으로_폴더를_만든다(tmp_path: Path) -> None:
    candidate = _folder(tmp_path, "e1", workflow="live")
    folder = _publish(Sources(candidate), tmp_path / "reports")
    assert folder.relative_to(tmp_path / "reports") == Path("live/20260912T030405Z-probe")


def test_재배포할_수_없는_데이터셋의_본문은_싣지_않는다(tmp_path: Path) -> None:
    candidate = _folder(tmp_path, "e1", dataset="aihub-sessions-8872")
    ExperimentFolder(candidate).append(
        {
            "case_id": "c",
            "condition": "baseline",
            "ok": True,
            "sections": {"overview": [{"content": "비밀 발화", "evidence": []}]},
        }
    )
    log = GradeLog(candidate)
    log.reset()
    log.append(GradeRecord("baseline", "c", "overview-0", "analysis-item", 5, "없음", "비밀 발화"))
    folder = _publish(Sources(candidate), tmp_path / "reports")
    assert "비밀 발화" not in _report(folder)


def test_설정이_고른_등급만_결과물_예시로_싣는다(tmp_path: Path) -> None:
    raw = yaml.safe_load(DEFAULT_SETTINGS.read_text(encoding="utf-8"))
    raw["report"] = {"example_grades": [3]}
    built = build_publication(
        Sources(_folder(tmp_path, "e1")),
        datasets=DATASETS,
        notes={},
        settings=BenchmarkSettings.model_validate(raw),
    )
    assert [example.grade.grade for example in built.examples] == [3]


def test_manifest_에_없는_필드는_기록_없음으로_적는다(tmp_path: Path) -> None:
    folder = _publish(Sources(_folder(tmp_path, "e1")), tmp_path / "reports")
    assert "- 데이터셋 지문: 기록 없음" in _report(folder)


def test_데이터셋_지문이_다른_두_결과는_나란히_놓지_않는다(tmp_path: Path) -> None:
    baseline = _folder(tmp_path, "e1", manifest={"dataset_fingerprint": "aaa"})
    candidate = _folder(tmp_path, "e2", manifest={"dataset_fingerprint": "bbb"})
    with pytest.raises(ReportError, match="데이터셋 지문"):
        _publish(Sources(candidate, baseline=baseline), tmp_path / "reports")


def test_정의가_선언한_변수_밖의_차이를_머리에_표시한다(tmp_path: Path) -> None:
    baseline = _folder(tmp_path, "e1", manifest={"policy_hashes": {"baseline": "p1"}})
    candidate = _folder(tmp_path, "e2", manifest={"policy_hashes": {"baseline": "p2"}})
    folder = _publish(Sources(candidate, baseline=baseline), tmp_path / "reports")
    assert "- 선언 밖 차이: policy_hashes" in _report(folder)


def test_발행과_비교가_같은_두_폴더에서_선언_밖_차이를_같게_센다(tmp_path: Path) -> None:
    served = [{"model": "m1", "provider": "p"}]
    baseline = _folder(
        tmp_path,
        "e1",
        variable="input",
        manifest={"policy_hashes": {"baseline": "p1"}, "served": served},
    )
    candidate = _folder(
        tmp_path,
        "e2",
        variable="input",
        manifest={"policy_hashes": {"baseline": "p2"}, "served": [{**served[0], "model": "m2"}]},
    )
    report = compare(baseline, candidate, DATASETS, notes={}, minimum_samples=100)
    published = _build(Sources(candidate, baseline=baseline))
    assert published.alignment is not None
    assert {d.field for d in published.alignment.undeclared_differences} == {
        d.field for d in report.alignment.undeclared_differences
    }


def test_모델이_초안을_쓴_해석은_모델_초안으로_표시한다(tmp_path: Path) -> None:
    candidate = _folder(tmp_path, "e1")
    (candidate / "verification.json").write_text('{"state": "검증됨"}', encoding="utf-8")
    notes: dict[str, object] = {"채택률": {"note": "짧은 회의가 많음", "drafted_by": "gpt-x"}}
    folder = _publish(Sources(candidate), tmp_path / "reports", notes, minimum_samples=1)
    assert "- 채택률: 짧은 회의가 많음 (모델 초안: gpt-x)" in _report(folder)


def test_별도_검증_폴더가_검증됐으면_판정자_지표를_관측에_싣는다(tmp_path: Path) -> None:
    candidate = _folder(tmp_path, "e1")
    verification = _folder(tmp_path, "verification")
    (verification / "verification.json").write_text('{"state": "검증됨"}', encoding="utf-8")
    publication = _build(Sources(candidate, verification=verification), minimum_samples=1)
    assert "채택률" in {line.candidate.name for line in publication.lines}


def test_보관_영수증이_없으면_원격_보관_안_함으로_적는다(tmp_path: Path) -> None:
    folder = _publish(Sources(_folder(tmp_path, "e1")), tmp_path / "reports")
    assert "- 원격 보관: 원격 보관 안 함" in _report(folder)


def test_보관_영수증의_키와_객체_버전을_재현_절에_싣는다(tmp_path: Path) -> None:
    candidate = _folder(tmp_path, "e1")
    receipt = {
        "remote": True,
        "bucket": "b",
        "objects": [{"key": "lanes/analysis/runs/e1/manifest.json", "version_id": "v1"}],
        "failed": [],
        "uploaded_at": "2026-09-12T03:10:00+00:00",
    }
    (candidate / "storage.json").write_text(json.dumps(receipt), encoding="utf-8")
    folder = _publish(Sources(candidate), tmp_path / "reports")
    assert "| lanes/analysis/runs/e1/manifest.json | v1 |" in _report(folder)


def test_녹음에서_재생한_채점을_재채점_근거에_적는다(tmp_path: Path) -> None:
    candidate = _folder(tmp_path, "e1", manifest={"judge_mode": "replay"})
    folder = _publish(Sources(candidate), tmp_path / "reports")
    assert "| 재채점 | 판정자 응답을 폴더 녹음에서 재생함 |" in _report(folder)


def test_실시간_기록이_근사_원장이면_한계에_근사와_명제_주입_여부를_적는다(tmp_path: Path) -> None:
    candidate = _folder(tmp_path, "e1", workflow="live")
    GradeLog(candidate).reset()
    ExperimentFolder(candidate).append(
        {
            "case_id": "c",
            "condition": "baseline",
            "ok": True,
            "batches": [],
            "ledger": {"approximate": True, "fed": False},
        }
    )
    folder = _publish(Sources(candidate), tmp_path / "reports")
    assert (
        "- 실시간 원장은 heymoa-server 의 적용 규칙을 흉내 낸 근사입니다. "
        "앞 명제를 다음 스냅숏에 싣지 않았습니다"
    ) in _report(folder)


def test_관측_표에_분모_옆_제외_수를_싣는다(tmp_path: Path) -> None:
    built = _build(Sources(_folder(tmp_path, "e1")))
    measure = Measure("주장 헛것률", 2, "주장", 0.1, 10, 1, excluded=3)
    report = render_publication(replace(built, lines=(Line(measure, measure, "양호", ""),)))
    assert "| 주장 헛것률 | 0.1 | 양호 | 10 | 3 | 1 | — |" in report


def test_발행은_모델을_부르지_않는다(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_: object, **__: object) -> None:
        raise AssertionError("발행이 네트워크로 나갔습니다")

    monkeypatch.setattr(httpx.Client, "send", refuse)
    monkeypatch.setattr(httpx.AsyncClient, "send", refuse)
    folder = _publish(Sources(_folder(tmp_path, "e1")), tmp_path / "reports")
    assert (folder / "report.md").is_file()


def test_주장_라벨_분포를_관측_절에_싣는다(tmp_path: Path) -> None:
    candidate = _folder(tmp_path, "e1")
    output = {
        "reason": "[1]",
        "status": "판정함",
        "label": "인용이 뒷받침함",
        "evidence_numbers": [1],
    }
    ClaimLog(candidate).append(
        ClaimRecord(
            "baseline",
            "c",
            "summary",
            "label",
            "candidate",
            "id",
            "주장",
            "판정함",
            "[1]",
            output,
            None,
            True,
        )  # fmt: skip
    )
    folder = _publish(Sources(candidate), tmp_path / "reports")
    assert "- 주장 라벨 분포: 주장 라벨 비율: 인용이 뒷받침함 1" in _report(folder)


def test_규칙_층_판정_수를_관측_절에_싣는다(tmp_path: Path) -> None:
    candidate = _folder(tmp_path, "e1")
    RuleCheckLog(candidate).append(
        RuleCheckRecord("baseline", "c", "rule", "row", "satisfied", "", False)
    )
    folder = _publish(Sources(candidate), tmp_path / "reports")
    assert "- 규칙 층: 규칙 통과 수 1" in _report(folder)
