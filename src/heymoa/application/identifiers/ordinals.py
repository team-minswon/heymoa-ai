"""모델에게 보이는 번호표입니다. 번호는 표 하나 안에서만 뜻이 있고, 되돌리기도 그 표가 합니다.

id(TSID)를 프롬프트에 그대로 실으면 토큰을 쓰고 모델이 정확히 옮기지도 못합니다. 그래서 lane 마다
1 부터 번호를 매겨 보이고 답의 번호를 id 로 되돌립니다. 그 `enumerate(…, 1)` 과
`items[number - 1]` 이 실시간·회의 분석·프로젝트 분석·채팅에 따로 있으면 렌더한 번호와 되돌린
번호가 어긋날 자리가 생기므로, 번호를 매기는 것과 되돌리는 것을 이 표 하나가 합니다.
"""

from collections.abc import Hashable, Iterable, Iterator

__all__ = ["OrdinalTable"]


class OrdinalTable[T: Hashable]:
    """넣은 순서가 번호입니다. 같은 것을 다시 넣으면 처음 받은 번호를 돌려줍니다.

    `prefix` 를 주면 `N3` 처럼 글자가 붙어 다른 표의 번호와 갈립니다. 한 프롬프트에 표가 여럿
    실리는 채팅이 씁니다. 분석·실시간은 출력 필드가 표를 가르므로 접두사가 없습니다.
    """

    def __init__(self, items: Iterable[T] = (), *, prefix: str = "") -> None:
        self._prefix = prefix
        self._items: list[T] = []
        self._numbers: dict[T, int] = {}
        for item in items:
            self.add_item(item)

    def add_item(self, item: T) -> int:
        """번호를 줍니다. 이미 있으면 그 번호입니다."""
        number = self._numbers.get(item)
        if number is None:
            self._items.append(item)
            number = self._numbers[item] = len(self._items)
        return number

    def label_of(self, item: T) -> str:
        """모델에게 보이는 표기입니다. 없던 것이면 번호를 새로 줍니다."""
        return f"{self._prefix}{self.add_item(item)}"

    def number_of(self, item: T) -> int:
        """이미 번호가 있는 것의 번호입니다. 렌더에 안 보인 것은 여기서 `KeyError` 입니다."""
        return self._numbers[item]

    def item_at(self, value: object) -> T | None:
        """모델이 적은 번호의 항목입니다. `3` 도 `N3` 도 `[N3]` 도 받고, 없으면 `None` 입니다."""
        number = self._parse(value)
        if number is None or not 1 <= number <= len(self._items):
            return None
        return self._items[number - 1]

    def require_item(self, value: object, what: str) -> T:
        """`item_at` 과 같되 없으면 올립니다. 결과를 통째로 거절하는 분석 lane 이 씁니다."""
        found = self.item_at(value)
        if found is None:
            raise ValueError(f"{what} 번호가 모델 입력에 없습니다")
        return found

    def numbered_items(self) -> Iterator[tuple[int, T]]:
        yield from enumerate(self._items, 1)

    def labeled_items(self) -> Iterator[tuple[str, T]]:
        for number, item in self.numbered_items():
            yield f"{self._prefix}{number}", item

    def __contains__(self, item: object) -> bool:
        return item in self._numbers

    def __iter__(self) -> Iterator[T]:
        return iter(self._items)

    def __len__(self) -> int:
        return len(self._items)

    def _parse(self, value: object) -> int | None:
        """모델은 번호를 정수로도 `N3` 표기 그대로도 냅니다. 남의 접두사는 받지 않습니다."""
        if isinstance(value, bool):
            return None
        if isinstance(value, int):
            return value
        if not isinstance(value, str):
            return None
        text = value.strip().strip("[]").strip()
        if self._prefix and text[: len(self._prefix)].upper() == self._prefix.upper():
            text = text[len(self._prefix) :]
        return int(text) if text.isdigit() else None
