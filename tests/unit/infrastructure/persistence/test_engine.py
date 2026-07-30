"""URL 방언. 같은 문자열을 SQLAlchemy와 psycopg가 나눠 씁니다."""

from heymoa.infrastructure.persistence.engine import psycopg_url


def test_checkpointer가_읽을_수_있게_방언을_뗀다() -> None:
    """psycopg는 SQLAlchemy 방언을 못 읽습니다 — `missing "=" after …`로 죽습니다."""
    assert psycopg_url("postgresql+psycopg://u:p@h:5432/db") == "postgresql://u:p@h:5432/db"


def test_방언이_없으면_그대로_둔다() -> None:
    assert psycopg_url("postgresql://u:p@h:5432/db") == "postgresql://u:p@h:5432/db"
