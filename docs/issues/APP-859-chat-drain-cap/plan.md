# 종료 때 채팅 턴 drain 상한 · 종료 프레임 · 락 해제

SIGTERM 때 `drain()` 이 도는 턴을 상한 없이 기다려, 120초(ECS `stopTimeout`)를 넘긴 턴이 종료 프레임 없이 SIGKILL 된다.
상한을 두고, 넘긴 턴은 `error(code=SERVICE_RESTARTING)` 를 쓰고 취소해 락을 푼다. 설계 근거: 통합 `시간-제약/계획/01-ai-종료-때-채팅-턴.md`(codex 검토 반영본).

| 단계 | 내용 | 판정 |
|---|---|---|
| 1 | `ServiceRestartingError`(domain) + `failures._CODES` 의 `SERVICE_RESTARTING` | `test_failures` |
| 2 | `ChatDrainPolicy(seconds 95, settle_seconds 5)` + `heymoa.yml`·`infra/policies/pair.yml`·`loading`·`container`·`main` 배선 | `test_manifest` (값·짝 manifest 일치) |
| 3 | `TurnRuns.drain`: `drain_seconds` 까지 기다리고, 넘긴 턴은 취소 + `_notify_restart`(shield, 5초 한도), `drain_settle_seconds` 뒤 반환 | `test_turn_runs` 단위 7종 |
| 4 | 실제 Valkey: 종료 프레임이 서고 채팅 락 키가 사라짐 | `tests/integration/test_chat_turn_runs.py` |
| 5 | 불변식: `seconds + settle_seconds + 닫기 여유 10 ≤ task-definition.stopTimeout` | `test_manifest` |
| 6 | 도커 SIGTERM 실측(lab, `llm-delay`) | 로그·시각 기록 |

## 종료 경로의 시간

`stop_intake()` 가 분석 큐 90초 타이머를 SIGTERM 직후 띄우므로(`queue_consumer.stop`) 분석 큐 종료는 채팅 drain 과 **병렬**이다.
경과 ≈ max(채팅 drain 상한 + 정착 기한, 분석 90 + 반환 3) + 닫기. 합이 아니다. split 모드(APP-855)에서는 채팅 서비스에 분석 항이 없다 — 불변식은 두 모드에서 선다.

## 하지 않는 것

체크포인트 재개, ai 박동·server 워치독 단축, `stopTimeout` 변경, 분석 큐 drain 변경, 자동 재전송. server 정산·web 문구는 APP-857·858.
