# codex 리뷰 회차

PR #146 (`feat/app-540/shortlist-ledger` → `pro-45/실시간-맥락-역할-경계-정리`). 전문은 PR 코멘트에 있다.

| 회차 | 범위 | 지적 | 수용 | 반려 | 남은 P1·P2 | 수정 |
|---|---|---|---|---|---|---|
| 1 | 전체 (base 대비) | P2 local ×1 | 1 | 0 | 0 | (아래) |

## 1회차

- **P2 local** `persistence/live/reconciliation/attempts.py::_promote` — 직접 승격이 마감에 잘려 `PreparedTransition(promotion=True)` 로 재생될 때 payload·상태·failure 만 옮기고 `record` 는 NULL 로 남는다. 수용. 승격 한 벌을 `statements.py::promote_row` 로 모아 직접 경로(`repository.py`)와 재조정 경로가 같이 쓴다. 통합 테스트 `test_promotion_reconcile은_주기_기록을_같이_올립니다` 추가.

같은 자리·같은 종류의 재발 없음 (첫 회차).
