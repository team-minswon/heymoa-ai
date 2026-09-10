"""띄우기 전에 봅니다. **띄운 뒤에 고치면 끼워맞추기입니다.**

여기서 막는 것은 전부 한 번씩 실제로 일어난 것들입니다. 없는 데이터셋을 가리키는 실험이
그냥 떴고, 미커밋 변경이 섞인 채로 돈 실험의 해시가 아무것도 안 가리켰습니다.
"""

import shutil
import subprocess
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from benchmarks.cassette.store import Mode
from benchmarks.datasets.card import CardNotFoundError, load_card
from benchmarks.experiment.definition import Experiment, Kind, Workflow

__all__ = ["NotReadyError", "Workspace", "problems_of", "require_ready"]


class NotReadyError(RuntimeError):
    """띄울 수 없습니다. 무엇이 걸렸는지 전부 담습니다 — 하나씩 고치면 왕복이 늘어납니다."""

    def __init__(self, problems: tuple[str, ...]) -> None:
        super().__init__("띄우기 전 검사에 걸렸습니다:\n  - " + "\n  - ".join(problems))
        self.problems = problems


@dataclass(frozen=True, slots=True)
class Workspace:
    """실험이 읽고 쓰는 자리들과 사람이 승인한 한도입니다."""

    repo: Path
    datasets: Path
    cassettes: Path
    results: Path
    total_usd: Decimal = Decimal("0")
    """유료 실행 전부를 합쳐 쓸 수 있는 돈입니다. 사람이 정합니다."""

    max_experiments: int = 0
    """유료로 돌릴 수 있는 실험 수입니다. 기본이 0 이라 아무것도 안 정하면 유료가 안 뜹니다."""


def problems_of(experiment: Experiment, workspace: Workspace) -> tuple[str, ...]:
    """띄우기 전에 걸리는 것 전부입니다. 비었으면 띄울 수 있습니다."""
    return (
        *_comparison_problems(experiment),
        *_workflow_problems(experiment),
        *_dataset_problems(experiment, workspace),
        *_tree_problems(workspace),
        *_cassette_problems(experiment, workspace),
        *_paid_problems(experiment),
        *_index_problems(experiment),
    )


def require_ready(experiment: Experiment, workspace: Workspace) -> None:
    """띄울 수 없으면 멈춥니다.

    Raises:
        NotReadyError: 하나라도 걸리면 걸린 것을 전부 담아 올립니다.
    """
    if problems := problems_of(experiment, workspace):
        raise NotReadyError(problems)


def _comparison_problems(experiment: Experiment) -> tuple[str, ...]:
    """비교는 조건의 정책 덮어쓰기가 붙기 전까지 막습니다.

    **막지 않으면 틀린 결론이 납니다.** 지금은 덮어쓸 값을 기록에만 남기고 실제로 안 바꿔서,
    두 조건이 같은 요청을 보내고 같은 답을 받습니다. 그 결과가 "차이 없음" 으로 읽힙니다.
    """
    if experiment.kind is not Kind.COMPARISON:
        return ()
    if any(condition.overrides for condition in experiment.conditions):
        return (
            "조건의 정책 덮어쓰기가 아직 안 붙습니다. 지금 비교하면 두 조건이 같은 답을 냅니다",
        )
    return ()


def _workflow_problems(experiment: Experiment) -> tuple[str, ...]:
    """실행기가 아직 회의 뒤 분석만 돌립니다.

    띄운 뒤에 케이스마다 실패로 남기면 실험 폴더가 하나 생기고 기록이 전부 실패로 찹니다.
    무엇을 못 하는지는 띄우기 전에 아는 것이라 여기서 막습니다.
    """
    if experiment.workflow is Workflow.ANALYSIS:
        return ()
    return (f"{experiment.workflow.value} 자리는 실행기에 아직 없습니다",)


def _dataset_problems(experiment: Experiment, workspace: Workspace) -> tuple[str, ...]:
    try:
        load_card(experiment.dataset, root=workspace.datasets)
    except CardNotFoundError:
        return (f"데이터셋 카드가 없습니다: {experiment.dataset}",)
    return ()


def _tree_problems(workspace: Workspace) -> tuple[str, ...]:
    """미커밋 변경을 막습니다. 해시 대조는 사후 발견이고 커밋은 예방입니다."""
    git = shutil.which("git")
    if git is None:
        return ("git 이 없어 트리 상태를 볼 수 없습니다",)
    dirty = subprocess.run(  # noqa: S603
        [git, "-C", str(workspace.repo), "status", "--porcelain"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    paths = tuple(line[3:] for line in dirty.splitlines() if line)
    if not paths:
        return ()
    return (f"미커밋 변경이 {len(paths)}건 있습니다: {', '.join(paths[:3])}",)


def _cassette_problems(experiment: Experiment, workspace: Workspace) -> tuple[str, ...]:
    """재생하려면 녹음이 있어야 합니다.

    카세트는 실험끼리 나눠 쓰므로 폴더 하나를 봅니다. 그 안에 이 실험이 필요한 키가 다 있는지는
    여기서 못 봅니다 — 요청을 만들어 봐야 알 수 있고, 없으면 그 케이스가 실패로 기록됩니다.
    """
    if experiment.mode is not Mode.REPLAY:
        return ()
    folder = workspace.cassettes
    if not folder.is_dir() or not any(folder.glob("*.json")):
        return (f"재생할 카세트가 없습니다: {folder}",)
    return ()


def _paid_problems(experiment: Experiment) -> tuple[str, ...]:
    """돈이 나가는 모드에는 승인과 상한이 둘 다 있어야 합니다.

    **모드만으로 과금이 시작됩니다.** `--mode live` 하나면 게이트웨이로 실제 요청이 나가므로,
    승인을 정의에만 물어보면 실행 인자 하나로 그 승인이 없는 실험이 돈을 씁니다.
    """
    if experiment.mode is Mode.REPLAY:
        if experiment.paid.enabled:
            return ("유료를 켰는데 모드가 재생입니다. 나가지 않으므로 둘 중 하나가 틀렸습니다",)
        return ()
    if not experiment.paid.enabled:
        return (
            f"{experiment.mode.value} 모드는 게이트웨이로 나갑니다. paid.enabled 가 필요합니다",
        )
    if experiment.paid.max_usd is None:
        return ("유료 실행에는 상한이 필요합니다",)
    return ()


def _index_problems(experiment: Experiment) -> tuple[str, ...]:
    """검색이 판정 대상이면 벡터와 실물 인덱스가 필요합니다.

    그 둘은 채점을 붙일 때 만듭니다. 지금은 그런 실험을 띄우지 않게 막기만 합니다 — 막지 않으면
    임베딩이 한 번도 안 돈 결과를 검색 품질로 읽게 됩니다.
    """
    if experiment.needs_index:
        return ("검색이 걸린 실험은 아직 못 돕니다. 벡터도 실물 인덱스도 없습니다",)
    return ()
