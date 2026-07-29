"""heymoa-server 내부 API의 공유 시크릿 헤더.

**두 슬라이스가 같이 씁니다** — 분석 callback과 채팅 컨텍스트 조회가 같은 헤더로 인증합니다.
한쪽에 두면 다른 쪽이 그 슬라이스를 import하게 되어 독립이 깨집니다.
"""

__all__ = ["HEADER"]

HEADER = "X-Internal-Token"
