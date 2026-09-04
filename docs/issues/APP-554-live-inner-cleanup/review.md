# codex 리뷰 회차

PR #144 (`feat/app-554/live-inner-cleanup` → `pro-45/실시간-맥락-역할-경계-정리`). 리뷰 로그는 세션 scratchpad 에, 전문은 PR 코멘트에 있다.

| 회차 | 범위 | 지적 | 수용 | 반려 | 남은 P1·P2 | 수정 |
|---|---|---|---|---|---|---|
| 1 | 전체 (base 대비, diff-first) | P2 ×2 (둘 다 local) | 2 | 0 | 0 | `22d5ce44` |
| 2 | 수정 커밋 `22d5ce44` + 주변 (`parse_output`·`Create`/`Update` 검증·replay `apply`·골든 로더) | 0 | — | — | 0 | — |

## 1회차

- **P2 local** `model_io/output.py` — `references` 에 `default_factory=list` 가 있어 필드가 빠진 항목이 `SCHEMA_INVALID` 없이 살았다. 수용. 기본값을 빼고 픽스처·헬퍼에 `references: []` 를 명시.
- **P2 local** `tests/replay/ledger.py` (지적은 `derive_changes.py:165` 를 가리켰지만 자리는 replay 원장) — CREATE 의 `created_sequence` 가 인용 전체의 최소라 REFERENCES 가 명제 자리를 앞으로 당겼다. 수용. SUPPORTS 의 최소로.

같은 자리·같은 종류의 재발 없음.
