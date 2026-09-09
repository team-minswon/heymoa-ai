"""띄우기 전에 봅니다. **띄운 뒤에 고치면 끼워맞추기입니다.**

여기서 막는 것은 전부 한 번씩 실제로 일어난 것들입니다. 없는 데이터셋을 가리키는 회차가
그냥 떴고, 미커밋 변경이 섞인 채로 돈 회차의 해시가 아무것도 안 가리켰습니다.
"""

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from benchmarks.cassette.store import Mode
from benchmarks.datasets.card import CardNotFoundError, load_card
from benchmarks.rounds.definition import Round

__all__ = ["NotReadyError", "Workspace", "problems_of", "require_ready"]


class NotReadyError(RuntimeError):
    """띄울 수 없습니다. 무엇이 걸렸는지 전부 담습니다 — 하나씩 고치면 왕복이 늘어납니다."""

    def __init__(self, problems: tuple[str, ...]) -> None:
        super().__init__("띄우기 전 검사에 걸렸습니다:\n  - " + "\n  - ".join(problems))
        self.problems = problems


@dataclass(frozen=True, slots=True)
class Workspace:
    """회차가 읽고 쓰는 자리들입니다."""

    repo: Path
    datasets: Path
    cassettes: Path


def problems_of(round_: Round, workspace: Workspace) -> tuple[str, ...]:
    """띄우기 전에 걸리는 것 전부입니다. 비었으면 띄울 수 있습니다."""
    return (
        *_dataset_problems(round_, workspace),
        *_tree_problems(workspace),
        *_cassette_problems(round_, workspace),
        *_paid_problems(round_),
        *_index_problems(round_),
    )


def require_ready(round_: Round, workspace: Workspace) -> None:
    """띄울 수 없으면 멈춥니다.

    Raises:
        NotReadyError: 하나라도 걸리면 걸린 것을 전부 담아 올립니다.
    """
    if problems := problems_of(round_, workspace):
        raise NotReadyError(problems)


def _dataset_problems(round_: Round, workspace: Workspace) -> tuple[str, ...]:
    try:
        load_card(round_.dataset, root=workspace.datasets)
    except CardNotFoundError:
        return (f"데이터셋 카드가 없습니다: {round_.dataset}",)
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


def _cassette_problems(round_: Round, workspace: Workspace) -> tuple[str, ...]:
    if round_.mode is not Mode.REPLAY:
        return ()
    folder = workspace.cassettes / round_.name
    if not folder.is_dir() or not any(folder.glob("*.json")):
        return (f"재생할 카세트가 없습니다: {folder}",)
    return ()


def _paid_problems(round_: Round) -> tuple[str, ...]:
    if not round_.paid.enabled:
        return ()
    if round_.mode is Mode.REPLAY:
        return ("유료를 켰는데 모드가 재생입니다. 나가지 않으므로 둘 중 하나가 틀렸습니다",)
    if round_.paid.max_usd is None:
        return ("유료 실행에는 상한이 필요합니다",)
    return ()


def _index_problems(round_: Round) -> tuple[str, ...]:
    """검색이 판정 대상이면 벡터와 실물 인덱스가 필요합니다.

    그 둘은 APP-575 가 만듭니다. 지금은 그런 회차를 띄우지 않게 막기만 합니다 — 막지 않으면
    의미 축이 한 번도 안 돈 결과를 검색 품질로 읽게 됩니다.
    """
    if round_.needs_index:
        return ("검색이 걸린 회차는 아직 못 돕니다. 벡터와 실물 인덱스는 APP-575 입니다",)
    return ()
