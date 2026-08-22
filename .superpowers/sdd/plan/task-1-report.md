# APP-466 Task 1 보고

## 상태

- 완료: live dispatch enum·DTO·네 port·공용 fake·순수 batch prefix 정책을 추가했습니다.
- 범위: persistence, HTTP adapter, dispatch service, worker는 변경하지 않았습니다.

## TDD 기록

| 단계 | 명령 | 결과 |
|---|---|---|
| RED 1 | `uv run pytest tests/unit/application/live/test_live_batching.py -q` | `live_dispatch` DTO 모듈이 없어 `ModuleNotFoundError`로 수집이 실패했습니다. |
| GREEN 1 | 같은 명령 | 정책과 DTO 최소 구현 뒤 9 passed였습니다. |
| RED 2 | 같은 명령 | `payloads` port 모듈이 없어 `ModuleNotFoundError`로 수집이 실패했습니다. |
| GREEN 2 | 같은 명령과 `uv run mypy` | port·공용 fake 뒤 10 passed, mypy 성공이었습니다. |
| 회귀 RED | 같은 명령 | segment text를 이어 세는 의도적 mutation에서 `test_token은_segment별로_따로_세어_합산합니다`가 `selection is None`으로 1 failed였습니다. |
| 최종 GREEN | 같은 명령과 `uv run mypy` | mutation 원복 뒤 11 passed, mypy 성공이었습니다. |

## 검증

- `uv run ruff check …` 통과했습니다.
- `uv run ruff format --check …` 통과했습니다.
- `uv run lint-imports --cache-dir .cache/import-linter`에서 7개 계약이 유지됐습니다.
- `git diff --check`에서 공백 오류가 없었습니다.

## Self-review

- Token은 `TokenCodec.size_of(segment.text)`를 segment마다 호출해 합산하고, `TiktokenCodec()` 기본 `o200k_base`를 쓰는 회귀로 확인했습니다.
- token·time·boundary gate와 종료 backlog/final tail, boundary 0·초과, 연속 sequence를 모두 focused test로 고정했습니다.
- application/domain에서 infrastructure/framework import가 추가되지 않았습니다.

## Concerns

- 이 단계의 port 시그니처와 fake는 다음 persistence/service 작업의 계약입니다. server 생성 계약 및 durable 원자성은 후속 Task 범위입니다.
