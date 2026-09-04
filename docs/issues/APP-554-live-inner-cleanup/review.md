# codex 리뷰 회차

PR #144 (`feat/app-554/live-inner-cleanup` → `pro-45/실시간-맥락-역할-경계-정리`). 리뷰 로그는 세션 scratchpad 에, 전문은 PR 코멘트에 있다.

| 회차 | 범위 | 지적 | 수용 | 반려 | 남은 P1·P2 | 수정 |
|---|---|---|---|---|---|---|
| 1 | 전체 (base 대비, diff-first) | P2 ×2 (둘 다 local) | 2 | 0 | 0 | `22d5ce44` |
| 2 | 수정 커밋 `22d5ce44` + 주변 (`parse_output`·`Create`/`Update` 검증·replay `apply`·골든 로더) | 0 | — | — | 0 | — |
| 3 | 전체 (diff-first) | P1 blast ×1, P2 local ×1 | 2 | 0 | 0 | `48467505` |
| 4 | 수정 커밋 `48467505`·`75effafb` + 주변 (원장 쓰기 경로 셋·조립 호출처·옛 앱의 읽기 경로) | 0 | — | — | 0 | — |
| 5 | 전체 (diff-first) | P2 local ×1 | 1 | 0 | 0 | `fee00888` |
| 6 | 수정 커밋 `fee00888`·`cd8e74a3` + 주변 (pair 픽스처·fake 모델) | P2 local ×1 | 1 | 0 | 0 | `56265863` |
| 7 | 수정 커밋 `56265863` + 주변 | P2 local ×1 (같은 자리 3회째) | 1 | 0 | 0 | `3d4b66d9` |
| 8 | 수정 커밋 `3d4b66d9` + 주변 (pair 파일 전체·픽스처) | 0 | — | — | 0 | — |
| 9 | (생략) | — | — | — | 0 | — |

## 1회차

- **P2 local** `model_io/output.py` — `references` 에 `default_factory=list` 가 있어 필드가 빠진 항목이 `SCHEMA_INVALID` 없이 살았다. 수용. 기본값을 빼고 픽스처·헬퍼에 `references: []` 를 명시.
- **P2 local** `tests/replay/ledger.py` (지적은 `derive_changes.py:165` 를 가리켰지만 자리는 replay 원장) — CREATE 의 `created_sequence` 가 인용 전체의 최소라 REFERENCES 가 명제 자리를 앞으로 당겼다. 수용. SUPPORTS 의 최소로.

같은 자리·같은 종류의 재발 없음.

## 3회차

- **P1 blast** `persistence/live/statements.py` — 새 앱이 `snapshot_key`·`payload_hash` 를 NULL 로 쓰면 앱만 되돌아간 배포에서 옛 앱이 미해결 attempt 를 payload 없음으로 보고 회의를 `BLOCKED_CONTRACT` 로 영구 차단한다. 수용. 2단계에서 "정책 셋째 줄이 받아들인 대가" 로 읽었던 것이 틀렸다 — 차단은 영구라 첫째 줄이고, payload 를 쥔 자리라 둘째 줄이다. sha256 을 두 칸에 같이 쓴다 (`48467505`).
- **P2 local** `policies/classification.py` — `max_window_lines` 와 `LiveContextPolicy.max_context_segments` 가 두 벌. 수용. 조립이 후자를 스키마까지 넘긴다.

같은 자리·같은 종류의 재발 없음 (1회차와 다른 자리).

## 5회차

- **P2 local** `tests/e2e/pair/test_live_lane.py` — 새 REFERENCES 테스트가 앞 테스트의 둘째 발화에 기대 단독 실행이면 30초 뒤 실패하고, `PAIR_KEEP` 재실행이면 정확히 1 을 기대해 실패한다. 수용. 자기 발화를 내고 1 이상을 본다 (`fee00888`). 단독 실행에서는 첫 발화와 같은 배치에 묶여 앞 맥락이 비었고, 첫 run 의 APPLIED 를 기다린 뒤 발화하게 했다 (`cd8e74a3`). 단독·파일 전체를 pair 로 확인.

같은 자리·같은 종류의 재발 없음.

## 6회차

- **P2 local** `tests/e2e/pair/test_live_lane.py` — 전역 `count > 0` 이라 `PAIR_KEEP` 재실행에서 이전 실행의 행으로 통과한다. 수용. 발화 전 개수를 재고 그보다 늘어나는 것을 본다 (`56265863`). 5회차와 같은 자리·같은 종류(상태 의존)의 **2회째**다. 한 번 더 나오면 패치를 멈추고 pair 파일의 순차 구조 자체를 본다.

## 7회차

- **P2 local** `tests/e2e/pair/test_live_lane.py` — 발화 전후 개수 비교도 앞 테스트가 남긴 처리 중 발화가 개수를 올릴 수 있어 거짓 양성이다. **같은 자리·같은 종류(상태·순서 의존)의 3회째**라 개수 패치를 멈추고 구조를 바꿨다 (`3d4b66d9`): 인용 → 변경 → run 을 따라가 이 발화의 sequence 를 덮는 run 에 REFERENCES 가 있는지를 본다. 배치 묶임과 이전 실행의 행에 둘 다 무관하다. 단독·전체·보존 환경 재실행을 pair 로 확인.
- 5~7회차의 세 지적은 전부 맞았고, 패치가 다음 패치를 부른 전형이었다. 처음부터 "무엇에 귀속되는가" 를 물었어야 했다.

## 9회차를 생략한 이유

5회차가 src 의 마지막 전체 범위 회차이고 그 뒤 src 는 안 바뀌었다. 바뀐 것은 pair 테스트 파일 하나이고
6·7·8회차가 그 파일을 세 번 봤다. 테스트 한 파일의 변경에는 "증분만 보면 파일 사이 상호작용을
놓친다" 는 위험이 없어 106 파일을 다시 읽히지 않는다. 프로토콜에 그 예외를 한 줄 적었다.
