"""띄우기 전에 봅니다. **띄운 뒤에 고치면 끼워맞추기입니다.**

여기서 막는 것은 전부 한 번씩 실제로 일어난 것들입니다. 없는 데이터셋을 가리키는 실험이
그냥 떴고, 미커밋 변경이 섞인 채로 돈 실험의 해시가 아무것도 안 가리켰습니다.
"""

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from benchmarks.budget.pricing import load_pricing
from benchmarks.cassette.store import Mode
from benchmarks.datasets.card import CardNotFoundError, load_card
from benchmarks.datasets.loading import session_origin
from benchmarks.experiment.adapters import ADAPTERS
from benchmarks.experiment.definition import Experiment
from benchmarks.experiment.overrides import OverrideError, apply_overrides
from heymoa.infrastructure.policies.loading import Policies, load_policies

__all__ = ["NotReadyError", "PaidRun", "Workspace", "problems_of", "require_ready"]


class NotReadyError(RuntimeError):
    """띄울 수 없습니다. 무엇이 걸렸는지 전부 담습니다 — 하나씩 고치면 왕복이 늘어납니다."""

    def __init__(self, problems: tuple[str, ...]) -> None:
        super().__init__("띄우기 전 검사에 걸렸습니다:\n  - " + "\n  - ".join(problems))
        self.problems = problems


# 승인한 유료 실행 조건은 실험 자리의 일부로만 쓰여 자리와 한 파일에 둡니다.
@dataclass(frozen=True, slots=True)
class PaidRun:
    """사람이 유료 실행을 승인했을 때의 조건입니다."""

    pricing: Path
    """값을 매길 단가 스냅숏입니다."""

    ledger: Path
    """기계 하나에 하나인 원장입니다."""


@dataclass(frozen=True, slots=True)
class Workspace:
    """실험이 읽고 쓰는 자리들과 사람이 승인한 한도입니다."""

    repo: Path
    datasets: Path
    cassettes: Path
    results: Path
    paid: PaidRun | None = None
    """없으면 게이트웨이로 나가는 모드를 띄우지 않습니다."""


def problems_of(
    experiment: Experiment, workspace: Workspace, policies: Policies | None = None
) -> tuple[str, ...]:
    """띄우기 전에 걸리는 것 전부입니다. 비었으면 띄울 수 있습니다.

    Args:
        experiment: 띄울 실험입니다.
        workspace: 실험이 읽고 쓰는 자리입니다.
        policies: 덮어쓰기를 적용해 볼 기준 정책입니다. 실행이 주입할 정책과 같아야 검사와
            실행이 같은 답을 냅니다. 없으면 배포 정책입니다.
    """
    return (
        *_override_problems(experiment, policies),
        *_workflow_problems(experiment),
        *_dataset_problems(experiment, workspace),
        *_tree_problems(workspace),
        *_cassette_problems(experiment, workspace),
        *_gateway_problems(experiment, workspace, policies),
        *_index_problems(experiment),
    )


def require_ready(
    experiment: Experiment, workspace: Workspace, policies: Policies | None = None
) -> None:
    """띄울 수 없으면 멈춥니다. 인자는 `problems_of` 와 같습니다.

    Raises:
        NotReadyError: 하나라도 걸리면 걸린 것을 전부 담아 올립니다.
    """
    if problems := problems_of(experiment, workspace, policies):
        raise NotReadyError(problems)


def _override_problems(experiment: Experiment, policies: Policies | None) -> tuple[str, ...]:
    """조건마다 덮어쓰기를 한 번씩 적용해 봅니다.

    **모르는 키는 정책 모델이 조용히 버립니다.** 띄운 뒤에 알면 조건이 안 바뀐 결과를 이미
    기록한 뒤라 여기서 막습니다.
    """
    if not any(condition.overrides for condition in experiment.conditions):
        return ()
    base = policies or load_policies()
    problems = []
    for condition in experiment.conditions:
        try:
            apply_overrides(base, condition.overrides)
        except OverrideError as error:
            problems.append(f"{condition.name}: {error}")
    return tuple(problems)


def _workflow_problems(experiment: Experiment) -> tuple[str, ...]:
    """실행기는 adapter 가 있는 자리만 돌립니다.

    띄운 뒤에 케이스마다 실패로 남기면 실험 폴더가 하나 생기고 기록이 전부 실패로 찹니다.
    무엇을 못 하는지는 띄우기 전에 아는 것이라 여기서 막습니다.
    """
    if experiment.workflow in ADAPTERS:
        return ()
    return (f"{experiment.workflow.value} 자리는 실행기에 아직 없습니다",)


def _dataset_problems(experiment: Experiment, workspace: Workspace) -> tuple[str, ...]:
    """카드가 있고 읽을 전사가 있는지 봅니다. 전사가 없으면 결과 폴더를 연 뒤에야 멈춥니다."""
    try:
        card = load_card(experiment.dataset, root=workspace.datasets)
    except CardNotFoundError:
        return (f"데이터셋 카드가 없습니다: {experiment.dataset}",)
    if session_origin(card, root=workspace.datasets) is None:
        return (f"{experiment.dataset} 에 읽을 전사가 없습니다. 카드의 fetch 로 본문을 받습니다",)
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


def _gateway_problems(
    experiment: Experiment, workspace: Workspace, policies: Policies | None
) -> tuple[str, ...]:
    """게이트웨이로 나가는 실행은 사람의 승인과 상한과 단가표가 있어야 뜹니다.

    **잔액은 여기서 안 봅니다.** 다 쓴 실험은 첫 요청에서 계측이 막고, 멈춘 이유가 기록에
    남습니다. 여기서 막으면 그 실험을 다시 띄웠다는 사실이 어디에도 안 남습니다.
    """
    if experiment.mode is Mode.REPLAY:
        return ()
    problems = []
    if experiment.max_usd is None:
        problems.append("유료 실행은 정의에 max_usd 가 있어야 합니다")
    if workspace.paid is None:
        problems.append(
            f"{experiment.mode.value} 모드는 게이트웨이로 나가 과금됩니다. --paid 로 승인해야 뜹니다"
        )
        return tuple(problems)
    return (*problems, *_pricing_problems(experiment, workspace.paid.pricing, policies))


def _pricing_problems(
    experiment: Experiment, pricing: Path, policies: Policies | None
) -> tuple[str, ...]:
    """조건마다 부를 모델이 단가표에 있는지 봅니다.

    없는 모델은 계측이 요청 전에 막지만, 띄운 뒤에 알면 결과 폴더가 실패로 찬 채 남습니다.
    """
    if not pricing.is_file():
        return (f"단가 스냅숏이 없습니다: {pricing}",)
    rates = load_pricing(pricing).rates
    base = policies or load_policies()
    models: set[str] = set()
    for condition in experiment.conditions:
        try:
            applied = apply_overrides(base, condition.overrides)
        except OverrideError:
            continue  # `_override_problems` 가 이미 보고합니다
        models |= {spec.model for spec in applied.call_sites()}
    if missing := sorted(models - rates.keys()):
        return (f"단가표에 없는 모델입니다: {', '.join(missing)}",)
    return ()


def _index_problems(experiment: Experiment) -> tuple[str, ...]:
    """검색이 판정 대상이면 벡터와 실물 인덱스가 필요합니다.

    그 둘은 채점을 붙일 때 만듭니다. 지금은 그런 실험을 띄우지 않게 막기만 합니다 — 막지 않으면
    임베딩이 한 번도 안 돈 결과를 검색 품질로 읽게 됩니다.
    """
    if experiment.needs_index:
        return ("검색이 걸린 실험은 아직 못 돕니다. 벡터도 실물 인덱스도 없습니다",)
    return ()
