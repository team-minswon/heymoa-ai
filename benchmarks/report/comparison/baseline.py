"""기준선 결과를 로컬 결과 자리에서 찾고, 없으면 결과 버킷에서 받습니다. 기준선 조건을 다시 돌리지 않습니다."""

from pathlib import Path

from benchmarks.experiment.definition import BaselineReference
from benchmarks.experiment.manifest import ExperimentRecord
from benchmarks.experiment.recording import ExperimentFolder
from benchmarks.report.comparison.alignment import ReportError
from benchmarks.storage.archive import ResultArchive

__all__ = ["fetch_baseline"]


def fetch_baseline(
    reference: BaselineReference, results: Path, archive: ResultArchive | None
) -> Path:
    """가리킨 기준선 결과 폴더입니다. 로컬에 있으면 그대로 쓰고, 없으면 받아 결과 자리에 둡니다.

    로컬에 있으면 버킷에 붙지 않습니다. 받다가 실패해도 반쯤 받은 폴더를 남기지 않는 것은
    `ResultArchive.fetch_run` 이 맡습니다 — 남으면 다음 비교가 그것을 기준선으로 읽습니다.

    Args:
        reference: 정의가 가리킨 기준선 결과입니다.
        results: 결과 폴더가 쌓이는 로컬 자리입니다.
        archive: 결과 보관소입니다. 없거나 버킷 설정이 없으면 받지 않습니다.

    Raises:
        ReportError: 로컬에 없는데 받을 버킷이 없거나, 찾은 폴더에 기록이 없거나, 기록의 커밋이 참조와
            다릅니다.
        StorageError: 버킷에서 받지 못했습니다.
    """
    folder = results / reference.run
    if not folder.exists():
        if archive is None or not archive.is_remote_enabled:
            raise ReportError(
                f"기준선 결과 `{reference.run}` 이 {results} 에 없고, 결과 버킷 설정"
                "(BENCHMARK_RESULTS_BUCKET)이 없어 받을 수 없습니다."
            )
        archive.fetch_run(reference.lane.value, reference.run, results)
    if not ExperimentFolder(folder).manifest.is_file():
        raise ReportError(f"기준선 결과 폴더에 manifest.json 이 없습니다: {folder}")
    record = ExperimentRecord.read(folder)
    conditions = set(record.conditions) or {
        row["condition"] for row in ExperimentFolder(folder).rows()
    }
    if len(conditions) != 1:
        raise ReportError(
            f"기준선 결과 `{reference.run}` 의 조건이 하나가 아닙니다: {len(conditions)}개"
        )
    revision = record.code_rev
    if not revision.startswith(reference.code_rev):
        raise ReportError(
            f"기준선 결과 `{reference.run}` 의 커밋이 가리킨 커밋과 다릅니다: "
            f"{revision[:12] or '없음'}·{reference.code_rev}"
        )
    return folder
