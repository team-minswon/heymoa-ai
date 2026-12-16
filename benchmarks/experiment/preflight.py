"""띄우기 전에 봅니다. **띄운 뒤에 고치면 끼워맞추기입니다.**

여기서 막는 것은 전부 한 번씩 실제로 일어난 것들입니다. 없는 데이터셋을 가리키는 실험이
그냥 떴고, 미커밋 변경이 섞인 채로 돈 실험의 해시가 아무것도 안 가리켰습니다.
"""

import shutil
import subprocess
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from benchmarks.budget.ledger import Ledger
from benchmarks.budget.meter import Budget
from benchmarks.budget.pricing import load_pricing
from benchmarks.cassette.store import Mode
from benchmarks.datasets.card import CardNotFoundError, DatasetCard, load_card
from benchmarks.datasets.fingerprint import (
    BodyCheck,
    body_check,
    find_stale_sample_cases,
    find_stale_store_sessions,
    load_index_rows,
)
from benchmarks.datasets.loading import Origin, load_store_sessions, session_origin
from benchmarks.datasets.validate import index_path
from benchmarks.experiment.adapters import ADAPTERS
from benchmarks.experiment.definition import Experiment, Student, Workflow
from benchmarks.experiment.overrides import (
    OverrideError,
    apply_overrides,
    known_prompt_names,
    prompt_file_problems,
    with_prompt_files,
)
from benchmarks.grading.models.rubric import judge_resources
from benchmarks.grading.seats import RUBRIC_OF
from benchmarks.languages import called_phrases, called_prompts, load_language_pack
from heymoa.domain.value_objects.language import Language
from heymoa.infrastructure.policies.loading import Policies, load_policies

__all__ = [
    "NotReadyError",
    "PaidRun",
    "Workspace",
    "problems_of",
    "require_ready",
]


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

    def to_budget(self, cap_usd: Decimal) -> Budget:
        """단가표를 읽어 이 원장에 적는 예산을 만듭니다. 원장 파일은 첫 기록 때 만듭니다."""
        return Budget(cap_usd, load_pricing(self.pricing), Ledger(self.ledger))


@dataclass(frozen=True, slots=True)
class Workspace:
    """실험이 읽고 쓰는 자리들과 사람이 승인한 한도입니다."""

    repo: Path
    datasets: Path
    cassettes: Path
    results: Path
    definitions: Path
    """실험 정의 파일이 있는 폴더입니다. 조건의 프롬프트 파일 경로를 여기서 풉니다."""

    paid: PaidRun | None = None
    """없으면 게이트웨이로 나가는 모드를 띄우지 않습니다."""

    index_database: str = ""
    """검색이 판정 대상인 실험이 실물 색인을 올릴 전용 Postgres 입니다. 비면 그런 실험을 띄우지 않습니다."""


def problems_of(
    experiment: Experiment,
    workspace: Workspace,
    policies: Policies | None = None,
    *,
    minimum_samples: int,
) -> tuple[str, ...]:
    """띄우기 전에 걸리는 것 전부입니다. 비었으면 띄울 수 있습니다.

    Args:
        experiment: 띄울 실험입니다.
        workspace: 실험이 읽고 쓰는 자리입니다.
        policies: 덮어쓰기를 적용해 볼 기준 정책입니다. 실행이 주입할 정책과 같아야 검사와
            실행이 같은 답을 냅니다. 없으면 배포 정책입니다.
        minimum_samples: 판정 기준의 `n_min` 이 넘어야 할 설정의 표본 하한입니다.
    """
    base = policies or load_language_pack(experiment.language).policies
    return (
        *_sample_problems(experiment, minimum_samples),
        *_override_problems(experiment, base),
        *_prompt_file_problems(experiment, workspace, base),
        *_language_problems(experiment, workspace, base),
        *_student_problems(experiment),
        *_workflow_problems(experiment),
        *_dataset_problems(experiment, workspace),
        *_tree_problems(workspace),
        *_cassette_problems(experiment, workspace),
        *_gateway_problems(experiment, workspace, base),
        *_index_problems(experiment, workspace),
    )


def require_ready(
    experiment: Experiment,
    workspace: Workspace,
    policies: Policies | None = None,
    *,
    minimum_samples: int,
) -> None:
    """띄울 수 없으면 멈춥니다. 인자는 `problems_of` 와 같습니다.

    Raises:
        NotReadyError: 하나라도 걸리면 걸린 것을 전부 담아 올립니다.
    """
    if problems := problems_of(
        experiment,
        workspace,
        policies,
        minimum_samples=minimum_samples,
    ):
        raise NotReadyError(problems)


def _sample_problems(experiment: Experiment, minimum_samples: int) -> tuple[str, ...]:
    """판정 기준의 표본 수가 하한을 넘는지 봅니다. 하한 아래로는 통과·미통과를 선언하지 않습니다."""
    criteria = experiment.criteria
    if criteria is None or criteria.n_min >= minimum_samples:
        return ()
    return (f"판정 기준의 n_min({criteria.n_min})이 표본 하한({minimum_samples})보다 낮습니다",)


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


def _prompt_file_problems(
    experiment: Experiment, workspace: Workspace, policies: Policies | None
) -> tuple[str, ...]:
    """조건이 적은 프롬프트 파일을 읽을 수 있는지 봅니다. 띄운 뒤에 알면 조건 하나가 통째로 실패로 찹니다."""
    if not any(condition.prompts for condition in experiment.conditions):
        return ()
    known = (policies or load_policies()).prompt_fallbacks.keys() | known_prompt_names()
    return tuple(
        problem
        for condition in experiment.conditions
        for problem in prompt_file_problems(condition, workspace.definitions, known)
    )


def _language_problems(
    experiment: Experiment, workspace: Workspace, base: Policies
) -> tuple[str, ...]:
    """한국어가 아닌 실행이 부를 지시문·입력 문구와 채점 자원이 그 언어에 다 있는지 봅니다.

    **빠진 것을 한국어로 채우지 않습니다.** 두 언어가 섞인 실행은 그 언어의 기준선이 될 수 없습니다.
    """
    if experiment.language is Language.KO:
        return ()
    if called_prompts(experiment.workflow, base) is None:
        return (
            f"{experiment.workflow.value} 실행기는 {experiment.language.value} 로 돌 수 없습니다",
        )
    missing: set[str] = set()
    for condition in experiment.conditions:
        try:
            # 주입한 지시문 파일도 그 언어 묶음을 채웁니다. 번역 기준선이 이 길로 돕니다.
            applied = apply_overrides(base, with_prompt_files(condition, workspace.definitions))
        except (OverrideError, OSError):
            continue  # `_override_problems`·`_prompt_file_problems` 가 이미 보고합니다
        missing |= (
            called_prompts(experiment.workflow, applied) or set()
        ) - applied.prompt_fallbacks.keys()
        missing |= called_phrases(experiment.workflow) - applied.phrases.keys()
    rubrics = judge_resources(experiment.language) / "rubrics"
    for name in (RUBRIC_OF[experiment.workflow], "scale"):
        if not (rubrics / f"{name}.yaml").is_file():
            missing.add(f"루브릭 {name}")
    if not (judge_resources(experiment.language) / "judge.yaml").is_file():
        missing.add("판정자 지시 문장")
    if missing:
        return (f"{experiment.language.value} 묶음에 없습니다: {', '.join(sorted(missing))}",)
    return ()


_CODEX_WORKFLOWS = frozenset({Workflow.LIVE, Workflow.MEETING_SUMMARY})
"""구독 학생은 구조화 출력만 흉내 내서, 도구를 묶어 부르는 채팅은 돌 수 없습니다."""


def _student_problems(experiment: Experiment) -> tuple[str, ...]:
    """구독 학생으로 돌 수 있는 실행인지 봅니다."""
    if experiment.student is not Student.CODEX:
        return ()
    problems = []
    if experiment.workflow not in _CODEX_WORKFLOWS:
        problems.append(f"{experiment.workflow.value} 실행기는 구독 학생으로 돌 수 없습니다")
    if experiment.mode is not Mode.LIVE:
        problems.append("구독 학생은 녹음을 지나지 않아 live 모드로만 돕니다")
    if experiment.needs_index:
        problems.append("구독 학생은 임베딩을 내지 않아 실물 색인을 쓰는 실험을 돌 수 없습니다")
    if any(key.endswith(".model") for c in experiment.conditions for key in c.overrides):
        problems.append(
            "구독 학생은 설정의 한 모델로만 불러 조건의 모델 덮어쓰기가 반영되지 않습니다"
        )
    return tuple(problems)


def _workflow_problems(experiment: Experiment) -> tuple[str, ...]:
    """실행기는 adapter 가 있는 자리만 돌립니다.

    띄운 뒤에 케이스마다 실패로 남기면 실험 폴더가 하나 생기고 기록이 전부 실패로 찹니다.
    무엇을 못 하는지는 띄우기 전에 아는 것이라 여기서 막습니다.
    """
    if experiment.workflow in ADAPTERS:
        return ()
    reason = _NOT_RUN_HERE.get(experiment.workflow, "실행기에 아직 없습니다")
    return (f"{experiment.workflow.value} 자리는 {reason}",)


_NOT_RUN_HERE = {
    Workflow.ANALYSIS: (
        "이 트리에서 돌지 않습니다. 3섹션 분석기가 지워져, 기준 기록은 병합 전 커밋에서 뜨고 "
        "여기서는 채점만 합니다"
    ),
}
"""실행기에서 뺀 자리와 그 이유입니다. 무엇을 하면 되는지까지 적어 되묻는 왕복을 줄입니다."""


def _dataset_problems(experiment: Experiment, workspace: Workspace) -> tuple[str, ...]:
    """카드가 있고 읽을 전사와 색인이 있는지 봅니다. 없으면 결과 폴더를 연 뒤에야 멈춥니다.

    색인은 케이스 본문 지문과 데이터셋 지문을 읽는 자리입니다.
    """
    try:
        card = load_card(experiment.dataset, root=workspace.datasets)
    except CardNotFoundError:
        return (f"데이터셋 카드가 없습니다: {experiment.dataset}",)
    problems = []
    origin = session_origin(card, root=workspace.datasets)
    if origin is None:
        problems.append(
            f"{experiment.dataset} 에 읽을 전사가 없습니다. 카드의 fetch 로 본문을 받습니다"
        )
    if not index_path(card, root=workspace.datasets).is_file():
        problems.append(f"{experiment.dataset} 의 색인이 없습니다. 본문 지문을 색인에서 읽습니다")
    elif origin is Origin.SAMPLES:
        rows = load_index_rows(card, root=workspace.datasets)
        if stale := find_stale_sample_cases(card, rows, root=workspace.datasets):
            problems.append(
                f"{experiment.dataset} 의 샘플 본문이 색인의 content_sha 와 다릅니다: "
                f"{', '.join(stale)}. 색인을 다시 만들거나 샘플을 되돌립니다"
            )
    elif origin is Origin.STORE:
        problems.extend(_store_body_problems(card, workspace.datasets))
    return tuple(problems)


def _store_body_problems(card: DatasetCard, root: Path) -> tuple[str, ...]:
    """store 본문을 다시 해시해 색인의 `body_sha` 와 대조합니다.

    색인에 `body_sha` 가 없으면 막지 않습니다. 실행 기록의 `dataset_body_check` 가 대조하지 못했다고 남깁니다.
    """
    rows = load_index_rows(card, root=root)
    if body_check(Origin.STORE.value, rows) is BodyCheck.UNVERIFIED:
        return ()
    try:
        sessions = load_store_sessions(root / "store" / card.name)
    except ValueError as error:
        return (f"{card.name} 의 store 본문을 읽지 못해 body_sha 와 대조하지 못했습니다: {error}",)
    if stale := find_stale_store_sessions(rows, sessions):
        return (
            f"{card.name} 의 store 본문이 색인의 body_sha 와 다릅니다: {', '.join(stale)}. "
            "본문을 다시 받거나 `scripts.migrate_datasets body-sha` 로 색인을 다시 채웁니다",
        )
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
    if experiment.mode is Mode.REPLAY or experiment.student is Student.CODEX:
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
        if experiment.needs_index:
            models.add(applied.gateway.embedding.model)
    if missing := sorted(models - rates.keys()):
        return (f"단가표에 없는 모델입니다: {', '.join(missing)}",)
    return ()


def _index_problems(experiment: Experiment, workspace: Workspace) -> tuple[str, ...]:
    """검색이 판정 대상이면 실물 색인을 올릴 DB 가 있어야 합니다.

    실물 색인은 채팅만 세웠습니다. 다른 자리를 그냥 띄우면 임베딩이 한 번도 안 돈 결과를 검색 품질로
    읽게 됩니다.
    """
    if not experiment.needs_index:
        return ()
    if experiment.workflow is not Workflow.CHAT:
        return ("실물 색인은 채팅 실험만 돕니다",)
    if not workspace.index_database:
        return ("실물 색인을 올릴 DB 가 없습니다. BENCHMARK_INDEX_DATABASE_URL 을 주세요",)
    return ()
