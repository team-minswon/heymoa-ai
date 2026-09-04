# codex 리뷰 회차

PR #146 (`feat/app-540/shortlist-ledger` → `pro-45/실시간-맥락-역할-경계-정리`). 전문은 PR 코멘트에 있다.

| 회차 | 범위 | 지적 | 수용 | 반려 | 남은 P1·P2 | 수정 |
|---|---|---|---|---|---|---|
| 1 | 전체 (base 대비) | P2 local ×1 | 1 | 0 | 0 | `8463b987` |
| 2 | 수정 커밋 `8463b987` + 주변 (`promote_row` 호출처 둘·`attempt_values`·`_apply_commit`) | 0 | — | — | 0 | — |
| 3 | 전체 (base 대비, diff-first) | P2 local ×2 | 2 | 0 | 0 | (아래) |

## 1회차

- **P2 local** `persistence/live/reconciliation/attempts.py::_promote` — 직접 승격이 마감에 잘려 `PreparedTransition(promotion=True)` 로 재생될 때 payload·상태·failure 만 옮기고 `record` 는 NULL 로 남는다. 수용. 승격 한 벌을 `statements.py::promote_row` 로 모아 직접 경로(`repository.py`)와 재조정 경로가 같이 쓴다. 통합 테스트 `test_promotion_reconcile은_주기_기록을_같이_올립니다` 추가.

같은 자리·같은 종류의 재발 없음 (첫 회차).

## 3회차

- **P2 local** `scripts/live_cycles.py` — `DATABASE_URL` 을 환경에서 직접 읽어 `.env` 만 있거나 AWS Secrets 로 조립하는 자리에서 앱은 붙고 스크립트는 못 붙는다. 수용. `DatabaseSettings().url` 로.
- **P2 local** `scripts/live_cycles.py` — `--note` 를 검증하지 않아 잘못된 입력이 빈 성공(exit 0)으로 끝난다. 수용. `parse_tsid` 로 검증(exit 2)하고 주기가 없으면 exit 1.

1·2회차와 다른 파일이고 같은 종류의 재발 아님. 3회를 넘긴 이유: 3회차가 1회차에 안 잡힌 새 파일(스크립트)을 처음 짚었고, 재발이 아니라 범위 차이다.
