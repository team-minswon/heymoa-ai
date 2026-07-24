# APP-161 구현 계획

```mermaid
flowchart LR
    T1[1 검증기 + 상수] --> T2[2 e2e 갱신·추가] --> T3[3 네 검사 2회] --> T4[4 아티팩트·PR]
```

## 1. 검증기 + 상수 (`src/heymoa_ai/presentation/schemas/analyses.py`)

- 모듈 상수 `CALLBACK_PATH = "/internal/v1/callbacks/analyses/{analysis_id}"`.
  docstring/주석에 출처(`../docs` origin/main `contracts/openapi3-ai.yml`)를 적는다
- `CreateAnalysisRequest`에 `model_validator(mode="after")` `_check_callback_path` 추가.
  `urlsplit(self.callbackUrl)`의 path가 `CALLBACK_PATH.format(analysis_id=self.analysisId)`와
  다르거나 query·fragment가 있으면 `ValueError`. 왜 막는지(404 → callback 유실) docstring
- `callbackUrl` Field description과 json_schema_extra 예시 경로도 상수에서 만든다
- `presentation/api/analyses.py`의 origin 검증은 그대로 둔다 (settings 필요, 자리 다름)

## 2. 테스트 (`tests/e2e/test_analyses.py`)

- 추가: 경로 불일치 parametrize 400 케이스 —
  `http://server/not-found`,
  `http://server/internal/v1/callbacks/analyses/OTHER`(analysisId 불일치),
  `http://server/internal/v1/callbacks/analyses/01JABCDEFGHIJ?x=1`(query),
  `http://server/internal/v1/callbacks/analyses/01JABCDEFGHIJ/`(trailing slash)
- 수정: `test_callbackUrl이_같은_origin이면_202다` — 다른 analysisId URL로 202를 기대하던
  것을 계약 경로 일치(포트 표기만 다른 `http://server:80/...` 같은 origin 동치) 케이스로 교체
- 검증 순서 주의: pydantic(경로)이 라우트(origin)보다 먼저 돈다. origin 400 테스트들의
  URL 경로가 계약 경로가 아니어도 400은 400이라 그대로 통과하지만, 의도(origin에서 막힘)가
  흐려지지 않는지 확인만 한다

## 3. 검사

`ruff check` · `mypy` · `lint-imports` · `pytest` 전부. pytest는 두 번 돌린다
(같은 DB 재사용 시 잔여 행 회귀 확인). 프롬프트 변경 없음 → eval 불필요

## 4. 커밋

`fix(analyses): callbackUrl 경로·analysisId 계약 일치 검증` — 명사형, Linear 키 없음
