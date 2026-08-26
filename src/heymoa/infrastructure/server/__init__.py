"""heymoa-server와 주고받는 어댑터.

**`external/`과 가릅니다.** 신뢰 경계가 다릅니다 — 여기는 우리와 server가 나눠 가진
공유 시크릿 헤더를 쓰고, `external/`은 사용자의 단기 토큰을 씁니다. 클라이언트를
공유하면 내부 토큰이 남의 호스트로 나갈 길이 생깁니다.

폴더 이름이 `http`였는데 `external/http.py`와 헷갈려서 바꿨습니다. 둘 다 HTTP인 것은
수단이고, 가르는 것은 누구와 말하느냐입니다.
"""

__all__ = ["INTERNAL_TOKEN_HEADER"]

INTERNAL_TOKEN_HEADER = "X-Internal-Token"  # noqa: S105 — 헤더 이름이지 시크릿 값이 아닙니다
"""내부 API 공유 시크릿 헤더입니다. 나가는 조회·callback과 들어오는 요청이 같이 씁니다."""
