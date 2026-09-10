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
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path

import yaml

from heymoa.infrastructure.policies.loading import MANIFEST_FILE, Manifest

__all__ = [
    "ExperimentRecord",
    "Tokens",
    "code_revision",
    "now",
    "policy_hash",
    "prompt_hashes",
]

_POLICY_PACKAGE = "heymoa.infrastructure.policies"


@dataclass(frozen=True, slots=True)
class Tokens:
    """실험이 쓴 토큰입니다. 다섯을 갈라 둡니다 — 캐시를 뭉개면 비용을 못 가릅니다."""

    input: int = 0
    cache_read: int = 0
    cache_write: int = 0
    reasoning: int = 0
    output: int = 0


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
    pricing_hash: str = ""
    conditions: dict[str, dict[str, object]] = field(default_factory=dict)

    actual: int = 0
    failed: int = 0
    cassette_misses: int = 0
    """재생할 응답이 없어 터진 호출 수입니다. 연결 오류와 가릅니다 — SDK 가 둘을 같은
    예외로 감싸서, 이 값이 없으면 카세트가 모자란 것을 네트워크 탓으로 읽습니다."""

    aborted: int = 0
    tokens: Tokens = field(default_factory=Tokens)
    estimated_usd: str = "0.000000"
    actual_usd: str | None = None
    """게이트웨이가 실비를 실어 주면 채웁니다. 안 주면 비워 둡니다 — 추정치를 실비로
    적으면 보고서가 안 잰 것을 쟀다고 말합니다."""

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
        return cls(**(saved | {"tokens": Tokens(**saved["tokens"])}))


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
    """프롬프트이 무엇이었는지입니다. 키마다 따로 둡니다 — 하나만 고쳤을 때 그것이 보입니다."""
    return {
        name: hashlib.sha256(text.encode()).hexdigest() for name, text in sorted(fallbacks.items())
    }


def policy_hash() -> str:
    """정책 파일 전부이 무엇이었는지입니다.

    **파일 이름을 여기 나열하지 않습니다.** manifest 가 무엇을 읽는지 이미 알고 있고, 자리가
    늘 때마다 이 함수를 고쳐야 한다면 어느 날 하나가 빠진 채로 실험이 돕니다.
    """
    package = resources.files(_POLICY_PACKAGE)
    digest = hashlib.sha256()
    for name in _policy_files():
        digest.update(name.encode())
        digest.update(package.joinpath(name).read_bytes())
    return digest.hexdigest()


def _policy_files() -> tuple[str, ...]:
    """정책이 읽는 파일 전부입니다. manifest 와 그것이 가리키는 것들입니다."""
    package = resources.files(_POLICY_PACKAGE)
    manifest = Manifest.model_validate(
        yaml.safe_load(package.joinpath(MANIFEST_FILE).read_text(encoding="utf-8"))
    )
    return (MANIFEST_FILE, *sorted(manifest.policies.model_dump().values()))


def now() -> str:
    """기록에 남길 시각입니다."""
    return datetime.now(UTC).isoformat()
