__all__ = ["INTERNAL_TOKEN_HEADER"]

INTERNAL_TOKEN_HEADER = "X-Internal-Token"  # noqa: S105 — 헤더 이름이지 시크릿 값이 아닙니다
"""내부 API 공유 시크릿 헤더입니다. 나가는 조회·callback과 들어오는 요청이 같이 씁니다."""
