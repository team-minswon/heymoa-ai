"""어노테이션으로 싱글턴을 채우는 등록기입니다."""

from typing import Annotated

import pytest

from heymoa.infrastructure.injection import Inject, Registry, component


class Engine:
    """조립이 밖에서 만들어 넣는 싱글턴입니다."""


@component
class Repository:
    def __init__(self, engine: Annotated[Engine, Inject], limit: int = 1) -> None:
        self.engine = engine
        self.limit = limit


class Broken(Repository):
    """`@component` 를 안 단 하위 클래스입니다. 시험 대역이 이 자리입니다."""


def _registry() -> tuple[Registry, Engine]:
    engine = Engine()
    registry = Registry()
    registry.singleton(Engine, engine)
    return registry, engine


def test_어노테이션을_단_인자에_싱글턴을_채웁니다() -> None:
    registry, engine = _registry()

    assert registry.get(Repository).engine is engine


def test_두_번_꺼내면_같은_것입니다() -> None:
    registry, _ = _registry()

    assert registry.get(Repository) is registry.get(Repository)


def test_값을_준_꺼내기는_싱글턴으로_남기지_않습니다() -> None:
    """같은 타입이라도 정책 값이 다르면 인스턴스가 갈립니다."""
    registry, _ = _registry()

    tuned = registry.get(Repository, limit=5)

    assert (tuned.limit, registry.get(Repository).limit) == (5, 1)


def test_component_가_아닌_타입은_못_만듭니다() -> None:
    """하위 클래스는 표식을 물려받지 않습니다. 대역이 몰래 운영 조립에 끼지 않습니다."""
    registry, _ = _registry()

    with pytest.raises(LookupError):
        registry.get(Broken)


def test_싱글턴이_없는_의존은_못_채웁니다() -> None:
    with pytest.raises(LookupError):
        Registry().get(Repository)
