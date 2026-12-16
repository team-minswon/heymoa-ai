"""모델에게 보일 번호를 매기고, 모델이 적은 번호를 항목으로 되돌리는 번호표입니다."""

from collections.abc import Hashable, Iterable, Iterator

__all__ = ["OrdinalTable"]


class OrdinalTable[T: Hashable]:
    """넣은 순서대로 1부터 번호를 매깁니다. 같은 항목을 다시 넣으면 처음 번호를 돌려줍니다.

    Args:
        items: 처음부터 번호를 매길 항목입니다.
        prefix: 번호 앞에 붙일 글자입니다. `N` 을 주면 `N3` 처럼 적습니다.
    """

    def __init__(self, items: Iterable[T] = (), *, prefix: str = "") -> None:
        self._prefix = prefix
        self._items: list[T] = []
        self._numbers: dict[T, int] = {}
        for item in items:
            self.add_item(item)

    def add_item(self, item: T) -> int:
        """항목에 번호를 매겨 돌려줍니다. 이미 있는 항목이면 그 번호를 돌려줍니다."""
        number = self._numbers.get(item)
        if number is None:
            self._items.append(item)
            number = self._numbers[item] = len(self._items)
        return number

    def label_of(self, item: T) -> str:
        """모델에게 보일 표기를 돌려줍니다. 처음 보는 항목이면 번호를 새로 매깁니다."""
        return f"{self._prefix}{self.add_item(item)}"

    def number_of(self, item: T) -> int:
        """번호를 이미 받은 항목의 번호를 돌려줍니다.

        Raises:
            KeyError: 번호를 받은 적 없는 항목입니다.
        """
        return self._numbers[item]

    def item_at(self, value: object) -> T | None:
        """모델이 적은 번호의 항목을 돌려줍니다.

        Args:
            value: `3`, `N3`, `[N3]` 꼴의 번호입니다.

        Returns:
            표에 없는 번호면 `None` 입니다.
        """
        number = self._parse(value)
        if number is None or not 1 <= number <= len(self._items):
            return None
        return self._items[number - 1]

    def require_item(self, value: object, what: str) -> T:
        """`item_at` 과 같지만 표에 없는 번호면 예외를 올립니다.

        Args:
            what: 오류 메시지에 넣을 항목 이름입니다.

        Raises:
            ValueError: 표에 없는 번호입니다.
        """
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
        """모델이 적은 번호를 정수로 읽습니다. 다른 표의 접두사가 붙었으면 `None` 입니다."""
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
