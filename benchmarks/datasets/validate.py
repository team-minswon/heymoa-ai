"""카드가 적은 것과 실물이 같은지입니다.

**카드가 정본이라고 적어 놓고 실물과 어긋나면 카드는 정본이 아닙니다.** 스물일곱 개를
스크립트로 옮기는 동안 줄이 조용히 빠지는 것을 여기서 잡습니다 — 실험을 돌려서 알면 이미
그 수를 인용한 뒤입니다.

카드 자체의 모양(빈 `fetch`, 모르는 `access`)은 `DatasetCard` 가 읽을 때 막으므로 여기서
다시 보지 않습니다.
"""

import json
from pathlib import Path
from typing import Any

from benchmarks.datasets.card import DatasetCard, Format, Visibility

__all__ = ["MismatchError", "index_path", "load_index", "problems_of", "require_matches"]

_CONTENT_FIELDS = frozenset({"text", "utterances", "content"})
"""식별자와 종류가 아닌 것들입니다. `structure_only` 색인에 있으면 안 됩니다."""


class MismatchError(ValueError):
    """카드와 실물이 다릅니다. 걸린 것을 전부 담습니다."""

    def __init__(self, name: str, problems: tuple[str, ...]) -> None:
        super().__init__(f"{name} 카드가 실물과 다릅니다:\n  - " + "\n  - ".join(problems))
        self.problems = problems


def index_path(card: DatasetCard, *, root: Path) -> Path:
    """그 카드의 색인 자리입니다.

    이름은 단위가 정합니다 — `unit: session` 이면 `session.jsonl` 입니다. 복수형을 만들지
    않는 것은 `query` 가 `querys` 가 되기 때문입니다. 카드에 파일 이름을 따로 두지 않는 것은
    그 값이 단위에서 나오기 때문입니다. 파생되는 값을 필드로 들면 둘이 어긋났을 때 어느 쪽이
    맞는지 다시 정해야 합니다.
    """
    return root / "index" / card.name / f"{card.unit}.jsonl"


def load_index(card: DatasetCard, *, root: Path) -> tuple[dict[str, Any], ...]:
    """색인의 행을 파일 순서대로 읽습니다. 빈 줄은 건너뜁니다.

    Raises:
        FileNotFoundError: 색인이 없습니다.
    """
    text = index_path(card, root=root).read_text(encoding="utf-8")
    return tuple(json.loads(line) for line in text.splitlines() if line.strip())


def problems_of(card: DatasetCard, *, root: Path) -> tuple[str, ...]:
    """이 카드에서 걸리는 것 전부입니다. 비었으면 카드와 실물이 같습니다."""
    index = index_path(card, root=root)
    if not index.is_file():
        return (f"색인이 없습니다: {index}",)
    rows = load_index(card, root=root)
    return (
        *_size_problems(card, rows),
        *_visibility_problems(card, rows),
        *_format_problems(card, root=root),
    )


def require_matches(card: DatasetCard, *, root: Path) -> None:
    """어긋나면 멈춥니다.

    Raises:
        MismatchError: 하나라도 걸리면 걸린 것을 전부 담아 올립니다.
    """
    if problems := problems_of(card, root=root):
        raise MismatchError(card.name, problems)


def _size_problems(card: DatasetCard, rows: tuple[dict[str, object], ...]) -> tuple[str, ...]:
    """카드가 말한 크기만큼 색인에 있나입니다.

    변환이 줄을 흘리면 여기서만 보입니다. 실험은 카드의 크기를 기대로 삼으므로, 색인이
    모자란 채로 돌면 기대를 못 채운 것이 데이터 탓인지 변환 탓인지 안 갈립니다.
    """
    if len(rows) == card.size:
        return ()
    return (f"카드는 {card.size} 인데 색인은 {len(rows)} 줄입니다",)


def _visibility_problems(card: DatasetCard, rows: tuple[dict[str, object], ...]) -> tuple[str, ...]:
    """식별자만 공개하기로 한 색인에 본문이 실려 있나입니다."""
    if card.visibility is not Visibility.STRUCTURE_ONLY:
        return ()
    leaked = sorted({key for row in rows for key in row} & _CONTENT_FIELDS)
    if not leaked:
        return ()
    return (f"식별자만 공개하는 색인에 본문이 있습니다: {', '.join(leaked)}",)


def _format_problems(card: DatasetCard, *, root: Path) -> tuple[str, ...]:
    """샘플이 곧 본문인 데이터셋에 샘플이 있나입니다.

    `parquet` 카드는 본문이 `store/` 에 있어도 없어도 보지 않습니다. 재배포가 막힌 데이터셋은
    새로 clone 한 트리에 본문이 없는 것이 정상이라, 보면 CI 가 늘 걸리고 통과시키려고 샘플을
    만들면 실사용자 발화가 커밋됩니다. 본문이 없으면 `load_sessions` 가 읽을 때 막습니다.
    """
    if card.format is not Format.JSON:
        return ()
    samples = root / "samples" / card.name
    return () if any(samples.glob("*.json")) else (f"샘플이 없습니다: {samples}",)
