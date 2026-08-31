# codex 리뷰 회차

## 회차 1 — HEAD `ab4402a` — 범위: 전체(`origin/proj-42...HEAD`)

- **[P1][blocking]** 채팅·분석 모델 이름이 게이트웨이 slug로 이관되지 않았다 —
  `infrastructure/policies/loading.py:78-82` (원인은 `profiles.yml`·`sections.yml`)

  `live.yml`과 `heymoa.yml`은 `openai/` 접두사가 붙었는데 `profiles.yml`·`sections.yml`의
  여섯 자리가 맨이름으로 남았다. 허용 provider를 채우고 기동하면 `call_sites()`가 그 여섯을
  그대로 내고, 게이트웨이가 404를 내서 앱이 요청을 받기 전에 종료된다.
  **빈 허용 목록이 이 결함을 가리고 있었다.**

- **[P2][blocking]** 작은 연결 풀에서 동시 실행 상한이 0이 된다 —
  `infrastructure/container/lanes.py:166-168`

  `pool_size=1, max_overflow=0, max_concurrency=1`이면 `capacity // 3`이 0이고
  `CapacityLimiter(0)`은 anyio가 받는다(리뷰가 실행해서 확인). 첫 회의가 limiter에서
  영원히 기다려 tick이 안 끝난다. 하한 검증도 조합 거부도 없다.

처리: 수용 2건 / 반려 0건
