"""어노테이션으로 싱글턴을 채우는 등록기입니다."""

import pytest

from heymoa.infrastructure import injection
from heymoa.infrastructure.injection import Injected, Registry, RegistryBuilder, component


class Engine:
    """조립이 밖에서 만들어 넣는 싱글턴입니다."""


@component
class Repository:
    def __init__(self, engine: Injected[Engine], limit: int = 1) -> None:
        self.engine = engine
        self.limit = limit


class Broken(Repository):
    """`@component` 를 안 단 하위 클래스입니다. 시험 대역이 이 자리입니다."""


@pytest.fixture(autouse=True)
def _only_local_components(monkeypatch: pytest.MonkeyPatch) -> None:
    """운영 DAO 는 이 시험의 등록기에 없는 DB 관문을 받습니다. 여기 정의한 것만 검사합니다."""
    monkeypatch.setattr(injection, "_COMPONENTS", [Repository])


def _registry() -> tuple[Registry, Engine]:
    engine = Engine()
    builder = RegistryBuilder()
    builder.singleton(Engine, engine)
    return builder.build(), engine


def test_어노테이션을_단_인자에_싱글턴을_채웁니다() -> None:
    registry, engine = _registry()

    assert registry.get(Repository).engine is engine


def test_두_번_꺼내면_같은_것입니다() -> None:
    registry, _ = _registry()

    assert registry.get(Repository) is registry.get(Repository)


def test_값을_주어_만든_것은_싱글턴과_따로입니다() -> None:
    """같은 타입이라도 정책 값이 다르면 인스턴스가 갈립니다."""
    registry, _ = _registry()

    tuned = registry.create(Repository, limit=5)

    assert (tuned.limit, registry.get(Repository).limit) == (5, 1)


def test_component_가_아닌_타입은_못_만듭니다() -> None:
    """하위 클래스는 표식을 물려받지 않습니다. 대역이 몰래 운영 조립에 끼지 않습니다."""
    registry, _ = _registry()

    with pytest.raises(LookupError):
        registry.get(Broken)


def test_같은_타입을_두_번_등록하면_실패합니다() -> None:
    builder = RegistryBuilder()
    builder.singleton(Engine, Engine())

    with pytest.raises(ValueError, match="두 번"):
        builder.singleton(Engine, Engine())


def test_등록되지_않은_의존을_받는_컴포넌트가_있으면_build가_실패합니다(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """첫 요청이 아니라 기동에서 드러나야 합니다."""
    monkeypatch.setattr(Repository, "__module__", "heymoa.fake")

    with pytest.raises(LookupError, match="Engine"):
        RegistryBuilder().build()


def test_순환하는_의존이면_build가_실패합니다(monkeypatch: pytest.MonkeyPatch) -> None:
    @component
    class Left:
        def __init__(self, right: "Injected[Right]") -> None: ...

    @component
    class Right:
        def __init__(self, left: Injected[Left]) -> None: ...

    for kind in (Left, Right):
        monkeypatch.setattr(kind, "__module__", "heymoa.fake")
    monkeypatch.setitem(globals(), "Right", Right)
    monkeypatch.setattr(injection, "_COMPONENTS", [Left, Right])

    with pytest.raises(LookupError, match="순환"):
        RegistryBuilder().build()


def test_완성된_등록기에는_등록할_자리가_없습니다() -> None:
    registry, _ = _registry()

    assert not hasattr(registry, "singleton")
