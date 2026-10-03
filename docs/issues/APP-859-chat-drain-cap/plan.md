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

## codex 적대 리뷰 반영(구현 뒤)

- 반영: 드레인 취소와 사용자 중지(감시자 취소)가 한 턴에 겹치면 락 해제 `await` 가 끊긴다(anyio shield 는 태스크 취소를 못 막는다, 실험으로 확인). 이미 한쪽이 취소한 턴은 다른 쪽이 다시 취소하지 않는다(`_stopping`·`_cut`).
- 반영: 종료 프레임 쓰기를 `shield` 대신 명시 태스크로 두고 한도(5초)를 넘기면 취소해 거둔다. 자원이 닫힌 뒤에 닿는 쓰기가 남지 않는다.
- 반영: `chat_drain` 절이 manifest 에서 빠지면 기본값으로 돌지 않고 기동을 막는다(필수로 바꿈).
- 기각: 정착 기한이 지나도 취소를 삼키는 턴은 락을 쥔 채 남는다는 지적. 취소를 삼키는 소스는 우리가 강제로 멈출 수 없고(락은 그 태스크의 `hold` 안에 있다), drain 이 대신 종료 프레임을 쓰면 그 턴이 이후 프레임을 또 써 종료 뒤 프레임이 된다. 결과는 SIGKILL 과 같고(락은 기한이 풂) 경고 로그가 남는다. 이 계획의 「하지 않는 것」 범위다.
- 일부 수용: 120초 예산 시험이 분석 큐 병렬 경로를 안 본다는 지적은 맞다. 도커 실측으로 채팅 경로의 닫기 시간(약 1초)을 쟀고 분석 큐를 켠 종료는 `measurement.md` 에 미측정으로 남겼다.
