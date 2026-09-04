# codex 리뷰 회차

PR #146 (`feat/app-540/shortlist-ledger` → `pro-45/실시간-맥락-역할-경계-정리`). 전문은 PR 코멘트에 있다.

| 회차 | 범위 | 지적 | 수용 | 반려 | 남은 P1·P2 | 수정 |
|---|---|---|---|---|---|---|
| 1 | 전체 (base 대비) | P2 local ×1 | 1 | 0 | 0 | `8463b987` |
| 2 | 수정 커밋 `8463b987` + 주변 (`promote_row` 호출처 둘·`attempt_values`·`_apply_commit`) | 0 | — | — | 0 | — |
| 3 | 전체 (base 대비, diff-first) | P2 local ×2 | 2 | 0 | 0 | `cea34e07` |
| 4 | 수정 커밋 `cea34e07` + 주변 (스크립트 전체·`DatabaseSettings`·`parse_tsid`·스크립트 테스트) | 0 | — | — | 0 | — |
| 5 | 전체 (base 대비, diff-first) | P2 local ×2 | 1 | 1 | 0 | `b51baefb` |
| 6 | 수정 커밋 `b51baefb` (docstring 넷 + review.md, 동작 변경 없음) | 0 | — | — | 0 | — |
| 7 | (생략) | — | — | — | 0 | — |

## 1회차

- **P2 local** `persistence/live/reconciliation/attempts.py::_promote` — 직접 승격이 마감에 잘려 `PreparedTransition(promotion=True)` 로 재생될 때 payload·상태·failure 만 옮기고 `record` 는 NULL 로 남는다. 수용. 승격 한 벌을 `statements.py::promote_row` 로 모아 직접 경로(`repository.py`)와 재조정 경로가 같이 쓴다. 통합 테스트 `test_promotion_reconcile은_주기_기록을_같이_올립니다` 추가.

같은 자리·같은 종류의 재발 없음 (첫 회차).

## 3회차

- **P2 local** `scripts/live_cycles.py` — `DATABASE_URL` 을 환경에서 직접 읽어 `.env` 만 있거나 AWS Secrets 로 조립하는 자리에서 앱은 붙고 스크립트는 못 붙는다. 수용. `DatabaseSettings().url` 로.
- **P2 local** `scripts/live_cycles.py` — `--note` 를 검증하지 않아 잘못된 입력이 빈 성공(exit 0)으로 끝난다. 수용. `parse_tsid` 로 검증(exit 2)하고 주기가 없으면 exit 1.

1·2회차와 다른 파일이고 같은 종류의 재발 아님. 3회를 넘긴 이유: 3회차가 1회차에 안 잡힌 새 파일(스크립트)을 처음 짚었고, 재발이 아니라 범위 차이다.

## 5회차

- **P2 local** `live_dispatch/execution.py` — 기록 조립 실패 뒤 `save_prepared` 가 마감을 넘기면 재조정이 실패 record 는 저장하지만 보고의 `cycle_record_error_type` 은 `None` 이다. **반려.** 원장 행에는 `{"error": …}` 가 남아 데이터는 안 잃고 스크립트가 보여 준다. 같은 마감 경로에서 `shortlist`·`unit_record_failure` 도 보고에서 빠지는 것이 기존 설계이고, 이것만 살리려면 가변 결과 가방을 돌려야 해서 writing-code 기준선 5 와 어긋난다. 남은 것에 둔다.
- **P2 local** 새 docstring 평어 (0013 마이그레이션, 새 테스트 모듈 셋). 수용. 존댓말로. 마이그레이션 0008~0012 의 docstring 은 평어라 그것을 따랐던 것인데 CLAUDE.md 가 docstring 을 존댓말로 정한다 — 옛 마이그레이션은 이 PR 이 안 건드린다.

## 7회차 생략

5회차(전체) 뒤의 수정이 docstring 문체 네 곳과 review.md 뿐이라 파일 사이 상호작용이 생길 자리가 없다. 6회차가 그 커밋을 봤다. 프로토콜의 예외(테스트 파일 하나)와 같은 이유로 전체 회차를 다시 돌리지 않는다.

## 남은 것

- 마감 재조정 경로의 `cycle_record_error_type`·`shortlist`·`unit_record_failure` 보고 유실. 지표가 그 한 주기를 못 세는 것이고 데이터는 있다. 셋을 한 번에 다룰 자리라 별도 후속.
- 옛 마이그레이션(0008~0012) docstring 의 평어.
