# 채팅 실행 임대와 쓰기 차단 구현

- 이슈: [APP-882](https://linear.app/minswon/issue/APP-882)
- spec: docs `docs/app-882/chat-heartbeat-contract:projects/_미분류/APP-882/spec.md` · 계약 검사 기준 `3ffd10c2d1755e76d17bb97f7ea4e7a915f1e640`
- 프로젝트 브랜치: 없음
- APP 브랜치: `feat/app-882/chat-lease-fencing` ← `dev @ 918ec148`
- 병합: 부모 세션의 로컬 통합 후 브라우저 PR
- 검증: `uv run ruff check .` · `uv run ruff format --check .` · `uv run mypy` · `uv run lint-imports --cache-dir .cache/import-linter` · `uv run pytest` · 계약 pair 검사

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 기존 두 202는 빈 본문이다. 선택 heartbeat 응답을 AI 수기 정본에 먼저 제안하고 APP-883 소비자와 토큰 경계를 합의했다. 스트림 프레임은 그대로다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | 정책의 기존 잠금과 실행 상한을 읽었다. 운영 갱신 지연은 측정하지 않았다. 기본 잠금 기한을 유지하고 짧은 정책 활성화는 혼합 배포 종료 후로 둔다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | `build_chat`, `main`, `TurnRunService.admit`, 메시지·승인 라우트, `PgCheckpointSaver.aput/aput_writes`, 실제 Valkey·Postgres fixture와 HTTP 더블을 조사했다 |
| 되돌리기 | 복구 비용은 얼마인가 | 추가 fence 표는 기존 checkpoint 표를 바꾸지 않는다. 서버 watchdog을 끄고 기존 잠금 정책으로 구 AI를 복구할 수 있다 |
| 사람에게 물은 것 | spec의 열린 질문에 답이 났나 | 사용자가 전체 이슈 구현을 명시 승인했다. 구현·로컬 검증을 끝내고 서버 결합·배포 확인은 완료 근거로 구분한다 |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `application/interfaces/locking.py`, `policies/runtime.py` | 고정 기한 잠금 | 갱신 정책·실행 임대 경계 |
| `infrastructure/persistence/turn_lock.py` | compare-token 해제 | 갱신·소유권 상실 취소·writer token |
| `infrastructure/persistence/checkpoints/` | 토큰 없는 쓰기 | 채팅별 fence 등록과 쓰기 트랜잭션 확인 |
| `migrations/versions/0027_chat_turn_fences.py` | 신규 | checkpoint 담당 token 행 |
| `turn_stream.py`, heartbeat 어댑터 | 취소 확인 append | writer token CAS append와 별도 실행 heartbeat |
| `turn_run_service.py`, 라우트·조립 | 빈 202 | 수락 전 heartbeat 확인과 선택 capability 응답 |

## 순서

### 1. 잠금 갱신과 체크포인트 차단

- 갱신 실패는 공유 임대를 무효화하고 실행을 한 번만 취소한다. 승인된 외부 쓰기 보호는 건드리지 않는다.
- fence claim은 채팅당 한번 PK upsert, checkpoint 쓰기는 같은 PK 행을 `FOR UPDATE`로 읽는다. 행 수는 채팅 수이며 전체 스캔·추가 인덱스는 없다. 각 트랜잭션은 기존 DB statement timeout 안에서 끝낸다.
- 정상 종료 뒤 버퍼 flush를 위해 writer token은 자기 TTL까지 남으며 오래된 실행의 토큰과 새 재개 토큰이 다르면 append를 거절한다.
- 검증: 정적 검사와 실제 Valkey·Postgres focused 검사. 되돌리기: 앱 revert, 추가 표 유지.

### 2. 실행 heartbeat와 수락 응답

- 자리 등록을 먼저 예약해 heartbeat I/O 동안 capacity 경쟁을 막는다. 초기 기록 실패는 202 전에 거절한다.
- 시작·재개마다 새 실행 token으로 기록하고 compare-token 갱신·삭제한다. heartbeat 종료는 WAITING·성공·실패·취소 모두 포함한다.
- 검증: 실제 heartbeat TTL/CAS, 202 compatibility, 서버 소비자 pair, 승인된 쓰기 중 소유권 상실. 되돌리기: 새 감시 OFF 후 앱 revert.

## 마지막 관문

테스트 담당의 실패 경로 검사, 전체 AI 게이트와 Claude CLI 독립 리뷰 후 부모에게 로컬 커밋을 전달한다. 실제 SIGKILL→서버 실패 판정은 APP-883 결합 검사로 남긴다. 검증되지 않은 운영 배포나 SIGKILL 결과를 완료로 기록하지 않는다.

## 안 하는 것

유료 eval, 공유 worktree 변경, 원격 push·PR·Actions, 서버 watchdog 구현, Redis Cluster 키 개편, 외부 제공자의 완료 기록 fencing.

검증은 통제된 외부 provider의 독립 Postgres 완료 기록과 후속 checkpoint 거절을 구분한다. 별도 운영 영수증 저장소를 검증했다는 뜻이 아니다. 전체 검사 중 드러난 BSD sed 실패는 별도 커밋 `49ff29af`에서 사용자 승인 범위로 수정했고 기존 배포 JSON 검사 18개를 통과했다.
