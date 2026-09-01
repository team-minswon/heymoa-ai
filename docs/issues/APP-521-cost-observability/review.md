# APP-521 리뷰 기록

## 1회차 — codex review CLI

- 범위: 전체 (`proj-42` 대비)
- 남은 P1: 0 · P2: 0
- 수용: 없음 (지적 없음)
- 반려: 없음

첫 실행이 exit 130 으로 나가서 판정을 안 믿고 같은 범위로 한 번 더 돌렸습니다. 두 번 다
"병합을 막을 결함 없음, P1·P2 0건" 이었고 두 번째는 exit 0 입니다.

## 리뷰 전에 이미 잡힌 것

codex 앞에서 잡혔습니다. 회차로 세지 않지만 같은 자리가 다시 나오는지 볼 때 필요합니다.

| 무엇 | 어디서 | 어떻게 |
|---|---|---|
| `record_usage` 호출이 넷이 아니라 셋. live 는 이미 `provider_request_id` 를 냄 | plan 의 spec 검토 | spec 을 고침 (`42f89aa` → `e63738f`) |
| 결손을 "usage 부재" 로 세면 `service_tier` 접두사 함정을 못 잡음 | plan 의 spec 검토 | 정의를 "파서가 못 읽은 자리" 로 바꾸고 live 줄에도 판정을 냄 |
| `_first_mapping` 이 비매핑 값을 빈 자리로 접어서 같은 함정이 남음 | tester | `fix(llm): 상세 자리의 비매핑 값 결손 판정 추가` (`42c8d54`) |
| `provider_request_ids` 가 "부른 순서대로" 쌓인다는 주석이 사실이 아님 (분석은 fan-out) | tester | `docs(observability): 호출 id 목록의 순서 설명 정정` (`0ebb325`) |

## 안 고치고 남긴 것

병합을 막지 않습니다. 후속으로 넘깁니다.

- **live `failed()` 의 `usage_unreadable=True`.** 사용량을 못 읽은 것이 사실이라 판정은
  맞습니다. 결손을 세는 쪽이 같은 줄의 `outcome` 을 같이 봐야 한다는 것만 남습니다
- **`record_usage` 의 둘째 인자가 선택.** 새 호출 자리가 id 를 빠뜨려도 아무 검사도
  안 빨개집니다. 필수로 바꾸면 토큰만 보는 기존 검사 열댓 개가 id 를 지어내야 합니다
- **결손이 있는 실행도 Langfuse 캐시 비율 점수를 그대로 발행.** spec 이 `cache_hit_ratio`
  를 안 건드리기로 못박았습니다. 로그 줄만 결손을 압니다
