"""실험 하나가 어떤 조건에서 돌았는지입니다.

**이것이 없으면 기록은 숫자 묶음일 뿐입니다.** 어느 코드로 어느 프롬프트와 정책을 써서 어느
데이터를 먹였는지가 여기 없으면, 두 실험을 나란히 놓을 때 무엇이 달랐는지 말할 수 없습니다.

JSON 키는 ontology 실험과 대조해야 하므로 그쪽 이름을 유지합니다. 실험을 코드에서는 `Experiment`
라 부르지만 파일에서는 `run` 입니다 — 제품에서 `run` 은 시도라 코드 어휘가 겹칩니다.
"""

import hashlib
import json
import shutil
import subprocess
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, fields
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel

from benchmarks.budget.meter import Meter
from heymoa.infrastructure.policies.loading import Policies

__all__ = [
    "NOT_BILLED",
    "ExperimentRecord",
    "call_site_settings",
    "code_revision",
    "now",
    "policy_hash",
    "prompt_hashes",
    "usage_of",
]

NOT_BILLED = "과금 없음"
"""과금되지 않은 실행의 비용 칸입니다. 0 을 적으면 공짜로 잰 실행과 안 잰 실행이 같아 보입니다."""


@dataclass
class ExperimentRecord:
    """실험의 실행 기록입니다."""

    run: str
    sequence: int
    """실행이 붙인 번호입니다. 1 부터 세고 ontology 의 번호를 잇지 않습니다."""

    kind: str
    """탐색·기준선·비교 중 무엇인가입니다. 탐색을 판정에 쓰지 않으려면 기록에 있어야 합니다."""

    workflow: str
    variable: str
    dataset: str
    mode: str
    expected: int

    code_rev: str = ""
    code_dirty: bool = False
    dataset_origin: str = ""
    """본문에서 읽었나 샘플로 물러섰나입니다. 같은 이름으로 다른 표본을 잰 실험을 가릅니다."""

    prompt_hash: dict[str, str] = field(default_factory=dict)
    policy_hash: str = ""
    cassette_hash: str = ""
    conditions: dict[str, dict[str, object]] = field(default_factory=dict)
    policy_hashes: dict[str, str] = field(default_factory=dict)
    """조건마다 실제로 주입한 정책의 지문입니다. 덮어쓰기 요청만 남기면 무엇이 주입됐는지 말하지
    못합니다."""

    prompt_hashes: dict[str, dict[str, str]] = field(default_factory=dict)
    """조건마다 실제로 주입한 프롬프트의 지문입니다. `policy_hashes` 는 프롬프트를 빼서, 프롬프트만
    바꾼 조건은 이것이 있어야 기준선과 갈립니다."""

    actual: int = 0
    failed: int = 0
    cassette_misses: int = 0
    """재생할 응답이 없어 터진 호출 수입니다. 연결 오류와 가릅니다 — SDK 가 둘을 같은
    예외로 감싸서, 이 값이 없으면 카세트가 모자란 것을 네트워크 탓으로 읽습니다."""

    usage: dict[str, dict[str, object]] = field(default_factory=dict)
    """자리(제품·판정자)마다 호출 수·못 읽은 호출 수·토큰 다섯 종·추정 USD 입니다.

    재생의 토큰은 녹음 당시 값입니다. 과금되지 않은 실행의 추정 USD 는 `NOT_BILLED` 입니다.
    """

    call_sites: dict[str, list[dict[str, object]]] = field(default_factory=dict)
    """조건마다 모델을 부르는 자리의 모델·effort·provider 입니다. 모델만 바꾼 조건이 여기서 갈립니다."""

    correspondence: dict[str, str] = field(default_factory=dict)
    """조건마다 배포와 어떻게 다른지입니다. "동작 같음"이 아닌 조건의 결과를 제품 동작으로 읽지 않습니다."""

    pricing_hash: str = NOT_BILLED
    """값을 매긴 단가 스냅숏의 지문입니다. 단가를 바꾸면 같은 토큰이라도 실험이 갈립니다."""

    cap_usd: str = NOT_BILLED
    """이 실험 이름의 상한입니다. 실행 한 번이 아니라 원장 전체에 걸립니다."""

    overspent_usd: str = NOT_BILLED
    """상한을 넘긴 추정 USD 입니다. 동시에 나간 호출이 각자 잔액을 보고 나가면 0 이 아닙니다."""

    aborted: int = 0
    """돌기 전에 멈춰서 못 돈 케이스 수입니다."""

    stopped_by: str = ""
    """중간에 멈춘 이유입니다. 비면 끝까지 돈 것입니다 — 못 돈 케이스가 있는데 이유가
    비어 있으면 그 자체가 결함입니다."""

    started_at: str | None = None
    finished_at: str | None = None

    @property
    def ok(self) -> bool:
        """끝났고 기대만큼 나왔나입니다. 부분 산출은 실패와 같이 봅니다."""
        return self.finished_at is not None and self.actual == self.expected and self.failed == 0

    def write(self, folder: Path) -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / "manifest.json"
        target.write_text(
            json.dumps(asdict(self) | {"ok": self.ok}, ensure_ascii=False, indent=2, sort_keys=True)
            + "\n",
            encoding="utf-8",
        )
        return target

    @classmethod
    def read(cls, folder: Path) -> "ExperimentRecord":
        """마감한 실험을 되읽습니다. 계산 필드는 다시 셉니다."""
        saved = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        saved.pop("ok", None)
        return cls(**saved)


def code_revision(repo: Path) -> tuple[str, bool]:
    """지금 코드가 어느 커밋이고 트리가 더러운지입니다."""
    git = shutil.which("git")
    if git is None:
        return ("", True)

    def read(*args: str) -> str:
        return subprocess.run(  # noqa: S603
            [git, "-C", str(repo), *args], capture_output=True, text=True, check=True
        ).stdout

    return (read("rev-parse", "HEAD").strip(), bool(read("status", "--porcelain").strip()))


def prompt_hashes(fallbacks: Mapping[str, str]) -> dict[str, str]:
    """프롬프트가 무엇이었는지입니다. 키마다 따로 둡니다 — 하나만 고쳤을 때 그것이 보입니다."""
    return {
        name: hashlib.sha256(text.encode()).hexdigest() for name, text in sorted(fallbacks.items())
    }


def policy_hash(policies: Policies) -> str:
    """실험이 **실제로 주입한** 정책이 무엇이었는지입니다.

    파일을 읽지 않고 값을 해시합니다. 배포 파일을 읽으면, 값을 바꿔 넣고 돌린 실험이 배포와
    같은 지문을 갖습니다 — 조건을 바꾼 실험 둘이 기록에서 구분되지 않습니다.

    프롬프트는 여기 안 넣습니다. `prompt_hashes` 가 키마다 따로 들어서, 하나만 고쳤을 때
    어느 것이 움직였는지 보입니다.
    """
    values = {
        name: _hashable(getattr(policies, name))
        for name in sorted(f.name for f in fields(policies))
        if name != "prompt_fallbacks"
    }
    return hashlib.sha256(
        json.dumps(values, sort_keys=True, ensure_ascii=False, default=str).encode()
    ).hexdigest()


def call_site_settings(policies: Policies) -> list[dict[str, object]]:
    """모델을 부르는 자리마다 무엇으로 불렀는지입니다."""
    return [
        spec.model_dump(mode="json", include={"key", "model", "effort", "providers", "prompt"})
        for spec in policies.call_sites()
    ]


def usage_of(meter: Meter) -> dict[str, dict[str, object]]:
    """계측이 센 것을 기록에 옮깁니다."""
    return {
        role.value: asdict(tally)
        | {
            "estimated_usd": str(tally.estimated_usd) if meter.is_billed else NOT_BILLED,
            "actual_usd": str(tally.actual_usd) if meter.is_billed else NOT_BILLED,
            "estimated_without_actual_usd": (
                str(tally.estimated_without_actual_usd) if meter.is_billed else NOT_BILLED
            ),
        }
        for role, tally in meter.tallies.items()
    }


def _hashable(value: object) -> object:
    return value.model_dump(mode="json") if isinstance(value, BaseModel) else value


def now() -> str:
    """기록에 남길 시각입니다."""
    return datetime.now(UTC).isoformat()
