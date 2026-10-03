"""어노테이션으로 의존을 받는 작은 등록기입니다.

생성자 인자에 `Annotated[T, Inject]` 를 달면 등록기가 `T` 의 싱글턴을 채웁니다. 꺼낼 수 있는 클래스는
`@component` 를 단 것뿐이고, 꺼낸 것도 싱글턴으로 남습니다. 라이브러리를 쓰지 않는 이유와 되돌리는
조건은 `docs/issues/APP-862-db-access-layer/plan.md` 9b 단계에 있습니다.
"""

from typing import Annotated, Any, cast, get_args, get_origin, get_type_hints

__all__ = ["Inject", "Registry", "component"]


class Inject:
    """생성자 인자에 다는 표식입니다. `database: Annotated[Database, Inject]`"""


def component[C: type](cls: C) -> C:
    """등록기가 만들어 줄 수 있는 클래스라고 표시합니다. 하위 클래스로 물려주지 않습니다."""
    setattr(cls, "__component__", cls)  # noqa: B010 — 표식 칸을 클래스에 직접 답니다
    return cls


class Registry:
    """타입마다 하나씩 들고 있습니다. 조립(`container()`)이 하나 만들어 씁니다."""

    def __init__(self) -> None:
        self._made: dict[type, Any] = {}

    def singleton(self, kind: object, value: object) -> None:
        """밖에서 만든 것을 그 타입의 싱글턴으로 둡니다. 엔진처럼 만드는 데 설정이 드는 것입니다."""
        self._made[cast(type, kind)] = value

    def get[T](self, kind: type[T], **given: Any) -> T:
        """싱글턴을 꺼내거나 처음이면 만듭니다.

        `given` 은 어노테이션으로 못 채우는 값(정책 값 · 임베딩 원천)입니다. 그 값이 있으면 같은 타입이라도
        인스턴스가 갈리므로 싱글턴으로 남기지 않습니다.

        Raises:
            LookupError: 싱글턴도 아니고 `@component` 도 아닌 타입입니다.
        """
        if not given and kind in self._made:
            return self._made[kind]  # type: ignore[no-any-return]
        if getattr(kind, "__component__", None) is not kind:
            raise LookupError(f"{kind.__name__} 은 등록기가 만들 수 없습니다")
        made = kind(**self._injected(kind), **given)
        if not given:
            self._made[kind] = made
        return made

    def _injected(self, kind: type) -> dict[str, Any]:
        hints = get_type_hints(cast(Any, kind).__init__, include_extras=True)
        return {
            name: self.get(get_args(hint)[0])
            for name, hint in hints.items()
            if get_origin(hint) is Annotated and Inject in get_args(hint)[1:]
        }
