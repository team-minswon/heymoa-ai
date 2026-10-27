from dataclasses import dataclass
from typing import Self

__all__ = ["NoteScopeVo", "SearchHitVo"]


@dataclass(frozen=True, slots=True)
class NoteScopeVo:
    """검색이 볼 노트 목록입니다. 노트가 허용된 것인지는 만드는 쪽이 확인합니다."""

    note_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "note_ids", tuple(self.note_ids))

    @classmethod
    def empty(cls) -> Self:
        return cls(())

    def __bool__(self) -> bool:
        return bool(self.note_ids)


@dataclass(frozen=True, slots=True)
class SearchHitVo:
    """어느 노트 어느 지점에서 이 말이 나왔는지입니다."""

    note_id: str
    text: str
    start_ms: int

    def __post_init__(self) -> None:
        if not self.note_id:
            raise ValueError("note_id가 비었습니다")
        if self.start_ms < 0:
            raise ValueError("시각이 음수입니다")
