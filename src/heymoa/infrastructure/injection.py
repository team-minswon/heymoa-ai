"""어노테이션으로 의존을 받는 작은 등록기입니다.

생성자 인자를 `Injected[T]` 로 적으면 등록기가 `T` 의 싱글턴을 채웁니다. 꺼낼 수 있는 클래스는
`@component` 를 단 것뿐입니다.
"""

from typing import Annotated, Any, TypeVar, cast, get_args, get_origin, get_type_hints

__all__ = ["Inject", "Injected", "Registry", "RegistryBuilder", "component"]

_PACKAGE = "heymoa."


class Inject:
    """생성자 인자에 다는 의존 표식입니다. 보통은 `Injected[T]` 로 씁니다."""


_T = TypeVar("_T")
Injected = Annotated[_T, Inject]
"""`database: Injected[TransactionRunner]` 처럼 씁니다."""

_COMPONENTS: list[type] = []


def component[C: type](cls: C) -> C:
    """등록기가 만들 수 있는 클래스로 표시합니다. 하위 클래스로 물려주지 않습니다."""
    setattr(cls, "__component__", cls)  # noqa: B010
    _COMPONENTS.append(cls)
    return cls


class RegistryBuilder:
    """기동 때 밖에서 만든 싱글턴(DB 관문 · 임베딩 원천)을 받아 등록기를 짓습니다."""

    def __init__(self) -> None:
        self._given: dict[type, Any] = {}

    def singleton(self, kind: object, value: object) -> None:
        """밖에서 만든 싱글턴을 등록합니다.

        Raises:
            ValueError: 같은 타입을 두 번 등록했습니다.
        """
        key = cast(type, kind)
        if key in self._given:
            raise ValueError(f"{key.__name__} 을 두 번 등록했습니다")
        self._given[key] = value

    def build(self) -> "Registry":
        """지금 import 된 `heymoa` 컴포넌트가 전부 채워지는지 확인하고 등록기를 냅니다.

        Raises:
            LookupError: 채울 수 없는 의존이나 순환이 있습니다.
        """
        for kind in _COMPONENTS:
            if kind.__module__.startswith(_PACKAGE):
                _check(kind, self._given, ())
        return Registry(dict(self._given))


class Registry:
    """등록이 끝난 뒤 꺼내기만 하는 등록기입니다."""

    def __init__(self, given: dict[type, Any]) -> None:
        self._made = given

    def get[T](self, kind: type[T]) -> T:
        """그 타입의 싱글턴을 돌려줍니다. 처음이면 만들어 둡니다.

        Raises:
            LookupError: 싱글턴도 아니고 `@component` 도 아닌 타입입니다.
        """
        if kind not in self._made:
            self._made[kind] = self.create(kind)
        return self._made[kind]  # type: ignore[no-any-return]

    def create[T](self, kind: type[T], **values: Any) -> T:
        """새로 만들어 돌려주고 남기지 않습니다.

        Args:
            values: 어노테이션으로 못 채우는 값(정책 값)입니다.
        """
        if not _is_component(kind):
            raise LookupError(f"{kind.__name__} 은 등록기가 만들 수 없습니다")
        injected: dict[str, Any] = {
            name: self.get(dependency) for name, dependency in _dependencies(kind)
        }
        return kind(**injected, **values)


def _is_component(kind: type) -> bool:
    return getattr(kind, "__component__", None) is kind


def _dependencies(kind: type) -> list[tuple[str, type]]:
    hints = get_type_hints(cast(Any, kind).__init__, include_extras=True)
    return [
        (name, get_args(hint)[0])
        for name, hint in hints.items()
        if get_origin(hint) is Annotated and Inject in get_args(hint)[1:]
    ]


def _check(kind: type, given: dict[type, Any], path: tuple[type, ...]) -> None:
    if kind in path:
        cycle = " → ".join(each.__name__ for each in (*path, kind))
        raise LookupError(f"의존이 순환합니다: {cycle}")
    for name, dependency in _dependencies(kind):
        if dependency in given:
            continue
        if not _is_component(dependency):
            raise LookupError(
                f"{kind.__name__}.{name} 이 받는 {dependency.__name__} 이 등록되지 않았습니다"
            )
        _check(dependency, given, (*path, kind))
