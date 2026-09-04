# codex 리뷰 회차

PR #147 (`feat/app-539/retraction-threshold` → `pro-45/실시간-맥락-역할-경계-정리`). 전문은 PR 코멘트에 있다.

| 회차 | 범위 | 지적 | 수용 | 반려 | 남은 P1·P2 | 수정 |
|---|---|---|---|---|---|---|
| 1 | 전체 (base 대비, diff-first) | P2 blast ×1 | 1 | 0 | 0 | `98a7f31f` |
| 2 | 수정 커밋 `98a7f31f` + 주변 | P2 blast ×2, P2 local ×1 | 3 | 0 | 0 | `b63d4833` |
| 3 | 수정 커밋 `b63d4833` + 주변 | P2 local ×1 | 1 | 0 | 0 | `38dfb164` |
| 4 | 전체 (base 대비, diff-first) | P2 blocking ×1, P2 local ×1 | 1 | 1 | 0 | `aed716c7` |
| 5 | 수정 커밋 `aed716c7` (test_retraction.py 한 줄) | 0 | — | — | 0 | — |
| 6 | (생략) | — | — | — | 0 | — |

## 1회차 — HEAD `c55112bb`, 수정 `98a7f31f`

- **P2 blast** `tests/evaluation/live_context/test_retraction.py` — 회차 일부가 모델 오류로 `NO_VOTE` 가 돼도 다수결이 남은 표로 판정하고 전부 `NO_VOTE` 일 때만 실패했다. 수용. `Summary.no_votes` 를 결과 JSON 에 싣고 하나라도 있으면 실패한다. 기록된 세 판은 `NO_VOTE` 0 이었다.

같은 자리·같은 종류의 재발 없음 (첫 회차).

## 2회차 — HEAD `98a7f31f`, 수정 `b63d4833`

- **P2 blast** `retraction/judge.py::Summary.no_votes` — 라벨이 붙은 케이스의 표만 세어 라벨 밖 주기의 호출 실패가 안 보였다. 수용. `summarize` 가 모든 보고서의 실패 주기를 `failed_cycles` 로 세고 `complete` 가 그것을 본다.
- **P2 blast** `test_retraction.py` — `ROUNDS=0` 이면 빈 표로 통과했다. 수용. `complete` 는 회차 ≥ 1 과 표가 회차 수만큼 있는 것도 본다.
- **P2 local** `review.md` 절 제목에 SHA. 수용.

실패 은폐 종류가 같은 파일에서 **2회째**다. 한 번 더 나오면 패치를 멈추고 판정 구조를 본다.

## 3회차 — HEAD `b63d4833`, 수정 `38dfb164`

- **P2 local** `tests/unit/evaluation/test_retraction_judge.py` — `failed_cycles` 를 생성자에 직접 넣어 `summarize` 의 집계 경로가 안 돌았다. 수용. 라벨 밖 세션의 실패 주기가 든 보고서를 `summarize` 에 넘겨 단언한다. 구현 변경 없음.

테스트 품질 지적이고 실패 은폐 재발은 아니다.

## 4회차 — HEAD `38dfb164`, 수정 `aed716c7`

- **P2 blocking** `tests/e2e/pair/test_live_lane.py` — `proposals` 테이블이 없다는 지적. **반려.** 서버 pro-45 의 `V44__proposal_ledger.sql` 이 `DROP TABLE context_candidates CASCADE` 뒤 후보 표를 `proposals` 로 두고, 이 PR 의 pair 실행이 6 passed 로 실제 통과했다. `infra/seed-pair.sh` 의 `state` 부명령이 옛 `context_candidates` 를 조회하는 것은 원래 있던 것이다.
- **P2 local** `test_retraction.py` — 결과 JSON 에 모델이 없었다. 수용. `policies.live.context.model`.

## 5회차 — HEAD `aed716c7`

P1·P2 없음.

## 6회차 생략

4회차(전체) 뒤의 수정이 `test_retraction.py` 한 줄이고 5회차가 그 커밋을 봤다. 프로토콜의 예외(테스트 파일 하나에 갇힌 수정)에 해당한다.

## 남은 것

- 양성 케이스에서 대상을 맞춘 RETRACT 와 엉뚱한 RETRACT 가 같은 주기에 나면 적중으로만 센다(tester). 측정 정의 후속
- `infra/seed-pair.sh state` 가 옛 `context_candidates` 를 조회한다. 이 PR 밖

# 후속 PR #148 — pair 채팅 lane 의 Valkey 턴 스트림 계약 정합

pro-45 통합 검증에서 나온 것이다. 제품 코드 변경 없음, 테스트와 pair 조립만.

## 1회차 — HEAD `81a64f95`, 수정 `1a1366e9`

- **P2 local** `tests/e2e/pair/conftest.py` — 리더가 producer 의 `stream_key` 를 가져와 계약 오류를 못 잡는다. 수용. server 의 키 계약 `heymoa:turn:{turnId}` 를 상수로 둔다.
- **P2 local** 같은 파일 — 기한이 지나도 부분 프레임을 성공처럼 돌려준다. 수용. 스크립트가 종료 코드 1 로 나가고 리더가 `AssertionError` 를 낸다.
- **P2 local** `tests/e2e/pair/test_chat_lane.py` — 고정 turnId 라 `PAIR_KEEP` 재실행이 지난 스트림으로 통과한다. 수용. chat id·turn id 를 호출마다 `new_tsid` 로 만든다.

pair 17 passed.

## 2회차 — HEAD `1a1366e9`

P1·P2 없음.
