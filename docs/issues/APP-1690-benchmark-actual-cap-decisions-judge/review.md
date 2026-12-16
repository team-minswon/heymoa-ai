# APP-1690 피어 리뷰

작성 Claude → 리뷰 Codex CLI(0.169.0). 기준 `b04cd8d47`(origin/dev).

## 1회차 — `22bcf6945`

- [P2][blocking] `benchmarks/commands/judging.py:56-57` — settings.yml 의 `judge_source: decisions` + `judge.model` 정상 설정도 `--judge-model` 이 없다는 이유로 막혔다. 수용. `d1e656936` 에서 「CLI 로만 decisions 로 바꾸고 `--judge-model` 없음」만 거절하도록 좁혔다.

## 2회차 — `d1e656936`

- 1회차 지적 해소.
- [P2][blocking] `benchmarks/grading/models/decisions.py:39-42` — `GATEWAY_BASE_URL` 없는 환경의 `--replay` 에서 상대 URL 로 `ValueError`(재현됨). 수용. `5e3cc84a9` 에서 주소가 비면 재생 전용 원점 `https://replay.invalid` 를 쓴다(과금 채점은 주소가 없으면 시작 전에 거절).

## 3회차 — `5e3cc84a9` (최종 전체 범위)

- 2회차 지적 해소. 수정 주변과 기준~대상 전체 범위에서 추가 차단 결함 없음.
- 합의. 남은 P1·P2 0.

## tester 가 남긴 확인 목록 (P3)

- `test_meter.py::test_잔액이_남으면_보낸다` 는 단언 없이 예외만 본다. `<`/`<=` 혼동을 잡아서 남겼다.
- `test_meter.py::test_실비를_집계에_더한다` 는 잔액 테스트와 겹쳐 보이나 다른 출력(집계)을 본다.
- 결정 판정자는 quality_checks(안전·schema 등)를 묻지 않는다. 모듈 docstring 에 적었다.
