"""결과 폴더 여럿을 읽어 연구 보고서에 실을 것을 모읍니다.

**모델을 부르지 않고 지금 시각을 읽지 않습니다.** 폴더 이름의 시각도 manifest 의 `started_at` 이라, 같은
결과 폴더를 넣으면 같은 바이트가 나옵니다.
"""

import hashlib
import json
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path

from benchmarks.datasets.card import load_card
from benchmarks.experiment.definition import load_experiment
from benchmarks.experiment.manifest import ExperimentRecord
from benchmarks.experiment.recording import ExperimentFolder
from benchmarks.grading.grades import ClaimLog, GradeLog, RuleCheckLog
from benchmarks.report.comparison.alignment import ReportError
from benchmarks.report.comparison.compare import (
    Line,
    compare,
    eligible_lines,
    lines_without_baseline,
    load_registered_bands,
    load_skipped_workflows,
)
from benchmarks.report.measures.bands import Band
from benchmarks.report.measures.claim_metrics import claim_label_measures
from benchmarks.report.measures.folder import measure_folder
from benchmarks.report.measures.measure import Measured
from benchmarks.report.measures.quality import rule_measures
from benchmarks.report.publication.contents import Note, Publication, Side, Sources
from benchmarks.report.publication.examples import build_examples
from benchmarks.settings import BenchmarkSettings

__all__ = ["build_publication"]


_STORAGE_RECEIPT = "storage.json"
"""결과를 버킷에 올린 영수증입니다. 결과가 아니라 올린 뒤에 생겨서 결과 폴더 지문에서 뺍니다."""


def build_publication(
    sources: Sources,
    *,
    datasets: Path,
    notes: Mapping[str, object],
    settings: BenchmarkSettings,
) -> Publication:
    """결과 폴더를 읽어 보고서에 실을 것을 모읍니다.

    Raises:
        ReportError: 시작 시각이 없거나, 두 결과의 데이터셋이 다르거나, 나란히 놓을 수 없거나, 구간 파일·
            해석 형식·예시를 실을 데이터셋을 읽지 못했습니다.
    """
    # Publication의 필드를 이 자리에서 한눈에 대조할 수 있게 조립 순서를 한 함수에 둡니다.
    candidate = _read_side(sources.candidate)
    baseline = _read_baseline(sources.baseline, candidate)
    parsed = _read_notes(notes)
    measured = measure_folder(sources.candidate, datasets)
    bands = load_registered_bands(measured)
    verification = (
        measure_folder(sources.verification, datasets) if sources.verification else measured
    )
    lines = _build_lines(
        sources, datasets, parsed, measured, verification.verification, bands, settings
    )
    card = load_card(candidate.experiment.dataset, root=datasets)
    grades = GradeLog(sources.candidate).read()
    return Publication(
        sources,
        _slug(candidate),
        candidate,
        baseline,
        card,
        measured,
        verification,
        lines,
        bands,
        grades,
        build_examples(candidate, card, grades, datasets, settings),
        parsed,
        load_skipped_workflows(),
        claim_label_measures(ClaimLog(sources.candidate).read()),
        rule_measures(RuleCheckLog(sources.candidate).read()),
    )


def _read_baseline(folder: Path | None, candidate: Side) -> Side | None:
    """기준선 폴더를 읽고 후보와 같은 데이터셋인지 봅니다. 기준선이 없으면 해당 없음입니다."""
    if folder is None:
        return None
    baseline = _read_side(folder)
    _require_same_dataset(baseline, candidate)
    return baseline


def _build_lines(
    sources: Sources,
    datasets: Path,
    notes: dict[str, Note],
    measured: Measured,
    verification: str,
    bands: dict[str, Band],
    settings: BenchmarkSettings,
) -> tuple[Line, ...]:
    """지표 줄입니다. 기준선이 있으면 `report` 와 같은 비교로 판정합니다."""
    minimum = settings.experiment.minimum_samples
    if sources.baseline is None:
        return eligible_lines(lines_without_baseline(measured, bands, minimum), verification)
    texts = {name: note.text for name, note in notes.items()}
    report = compare(
        sources.baseline,
        sources.candidate,
        datasets,
        notes=texts,
        minimum_samples=minimum,
        verification=verification,
    )
    return report.lines


def _read_side(folder: Path) -> Side:
    directory = ExperimentFolder(folder)
    receipt = folder / _STORAGE_RECEIPT
    return Side(
        folder,
        load_experiment(directory.definition),
        ExperimentRecord.read(folder),
        directory.read_grading(),
        json.loads(receipt.read_text(encoding="utf-8")) if receipt.is_file() else None,
        _read_ledger_fed(directory),
        _folder_fingerprint(folder),
    )


def _read_ledger_fed(directory: ExperimentFolder) -> frozenset[bool]:
    ledgers = (row.get("ledger") for row in directory.rows())
    return frozenset(
        bool(ledger.get("fed"))
        for ledger in ledgers
        if isinstance(ledger, dict) and ledger.get("approximate")
    )


def _folder_fingerprint(folder: Path) -> str:
    """결과 폴더의 파일 이름과 바이트로 셉니다. 폴더 안의 보고서와 보관 영수증은 결과가 아니라서 뺍니다."""
    digest = hashlib.sha256()
    for path in sorted(folder.iterdir()):
        if path.is_file() and not path.name.startswith("report-") and path.name != _STORAGE_RECEIPT:
            digest.update(path.name.encode() + b"\0" + path.read_bytes())
    return digest.hexdigest()


def _require_same_dataset(baseline: Side, candidate: Side) -> None:
    """같은 표본이 아니면 나란히 놓지 않습니다. 지문이 한쪽이라도 없으면 막지 않고 보고서 한계에 적습니다."""
    if baseline.experiment.dataset != candidate.experiment.dataset:
        raise ReportError(
            f"데이터셋이 다른 두 결과는 나란히 놓지 않습니다: "
            f"{baseline.experiment.dataset}·{candidate.experiment.dataset}"
        )
    left, right = (side.record.dataset_fingerprint for side in (baseline, candidate))
    if left and right and left != right:
        raise ReportError(f"데이터셋 지문이 다른 두 결과는 나란히 놓지 않습니다: {left}·{right}")


def _slug(side: Side) -> Path:
    started = side.record.started_at
    if not started:
        raise ReportError(
            f"시작 시각 기록이 없어 보고서 폴더 이름을 정하지 못합니다: {side.folder}"
        )
    moment = datetime.fromisoformat(started).astimezone(UTC)
    experiment = side.experiment
    return Path(experiment.workflow.value) / f"{moment:%Y%m%dT%H%M%SZ}-{experiment.name}"


def _read_notes(raw: Mapping[str, object]) -> dict[str, Note]:
    """지표 → 원인 문자열이거나, 모델 초안이면 `{note, drafted_by}` 입니다."""
    notes = {}
    for name, value in raw.items():
        if isinstance(value, str):
            notes[name] = Note(value, None)
        elif isinstance(value, dict) and isinstance(value.get("note"), str):
            drafted_by = value.get("drafted_by")
            notes[name] = Note(value["note"], str(drafted_by) if drafted_by else None)
        else:
            raise ReportError(
                f"해석은 문자열이거나 note·drafted_by 를 가진 객체여야 합니다: {name}"
            )
    return notes
