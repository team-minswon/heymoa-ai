# 마커 없이 도는 tests/harness_loop — 구현 계획

## 순서 <!-- designer -->

```mermaid
flowchart LR
    T1["1 Linear 클라이언트 테스트<br/>`test_linear.py`"] --> T2["2 큐 소진 루프 테스트<br/>`test_work_loop.py`"] --> T3["3 존치 범위 ADR<br/>`docs/decisions/`"]
```

1이 먼저인 것은 자리(`tests/unit/harness_loop/__init__.py`)를 같이 만들기 때문이다.
2는 1의 자리에만 기대고 내용은 안 기댄다. 3은 앞의 둘이 무엇을 안 덮었는지 확정된 뒤라야 쓴다.

## 태스크 <!-- designer -->

### 1. Linear 클라이언트 단위 테스트

- **고칠 것**: `tests/unit/harness_loop/__init__.py` · `tests/unit/harness_loop/test_linear.py`
- **무엇을**: `LinearClient(api_key=..., transport=httpx.MockTransport(...))`로 응답을 짜서
  정렬·필터·페이지네이션과 에러 경로를 본다. `api_key`를 항상 명시로 넘겨 `.env`를 안 읽게 한다.
  `61a6548^:tests/harness_loop/test_linear.py`(213줄)에서 지금도 참인 것만 꺼내 쓴다
- **덮는 케이스**: spec 「테스트 케이스」의 1~12
- **검증**: `env -u LINEAR_API_KEY uv run pytest tests/unit/harness_loop/test_linear.py -q` 를
  돌려서 케이스 12건이 통과하면 됩니다

### 2. 큐 소진 루프 단위 테스트

- **고칠 것**: `tests/unit/harness_loop/test_work_loop.py`
- **무엇을**: 가짜 `LinearPort`(호출 기록만 남기는 것)와 가짜 `runner`를 주입해
  `work()`·`run_one()`의 예외 격리·집계·호출 순서를 본다. `worker.run_issue`와 `land`는
  import하지 않는다 — 부르면 SDK 세션과 `gh`·`git`이 실제로 나간다
- **덮는 케이스**: spec 「테스트 케이스」의 13~24
- **검증**: `uv run pytest tests/unit/harness_loop -m "unit and not eval" -q` 의 건수가
  `uv run pytest tests/unit/harness_loop -q` 와 같으면 마커가 자동으로 붙은 것입니다

### 3. 존치 범위 ADR과 색인 한 줄

- **고칠 것**: `docs/decisions/2026-08-02-harness-loop-retention.md` · `docs/README.md`
- **무엇을**: `linear.py`와 `__main__.work`는 v004가 대체할 때까지 존치하고 테스트로 지킨다,
  `land.py`와 `worker.py`는 테스트를 안 붙이고 v004에 그 단계가 생기면 지운다를 적는다.
  frontmatter는 `scope: harness` · `status: active`, 되돌리는 조건은 spec의 표를 따른다.
  후속으로 뺀 둘(리뷰 판정기 이중화, `_HARNESS_PREFIXES`의 죽은 경로)을 한 줄로 남긴다
- **덮는 케이스**: 없습니다 (문서 태스크입니다)
- **검증**: `uv run pytest tests/unit/rules/test_docs_index.py -q` 를 돌려서 전건 통과하면
  ADR이 결정 표와 맞은 것입니다

### 4. 검사 넷

- **고칠 것**: 없습니다 (판정만 합니다)
- **무엇을**: 새 테스트가 strict mypy와 ruff를 통과하는지, 규칙 테스트가 안 깨졌는지 본다
- **덮는 케이스**: spec 「성공 기준」 전체
- **검증**: `uv run ruff check .` · `uv run mypy` · `uv run lint-imports --cache-dir .cache/import-linter` ·
  `uv run pytest -m "not eval"` 넷이 전부 통과하면 됩니다

## 반박에 대한 답 <!-- designer -->

| 반박 | 어떻게 했나 |
|---|---|
| 1. 폐기도 존치도 아닌 코드에 테스트를 붙인다 | 고쳤습니다. 「하려는 것」이 네 파일의 처지를 표로 갈랐습니다 — `linear.py`·`__main__.work`만 존치(테스트 붙임), `land.py`·`worker.py`는 폐기 예정(안 붙임). 진단서를 부분적으로 뒤집는 결정이므로 태스크 3이 ADR 한 장과 색인 한 줄을 냅니다 |
| 2. 리뷰 판정이 두 벌인데 안 도는 쪽을 계약으로 굳힌다 | 고쳤습니다. `review_clean`·`_round_bodies`를 범위에서 뺐습니다. 이중화는 「걸쳐 있는 것」에 적고 후속 이슈로 넘깁니다. 판정기를 합치는 것은 이 이슈보다 큽니다 |
| 3. 이음매가 없어서 `land()` 테스트가 진짜 `gh`·`git`을 실행한다 | 고쳤습니다. `land()`를 아예 안 부릅니다. 쓰는 이음매는 이미 열려 있는 셋(`LinearPort`·`runner=`·`transport=`)뿐이고, 사설 이름 monkeypatch를 쓰지 않습니다. 성공 기준에 `! grep -rq "harness_loop.land" tests/unit/harness_loop` 를 판정으로 붙였습니다 |
| 4. `LinearClient` 테스트가 `.env` 때문에 로컬과 CI에서 다르게 돈다 | 고쳤습니다. 케이스 12가 `api_key=""`를 명시로 넘겨 판정하고, 인자 없는 생성자를 부르는 케이스는 안 씁니다. 검증 명령도 `env -u LINEAR_API_KEY`로 돌립니다. 덧붙여 이 워크트리에는 `.env`가 없다는 것을 확인했지만, 없는 쪽에 기대지 않고 설계했습니다 |
| 5. 「성공 기준」을 판정할 명령이 레포에 없다 | 고쳤습니다. 커버리지 도구를 안 들이고 (「검토한 다른 안」에 비용을 적었습니다) 파일 경로·마커 건수·`grep`으로 판정하는 기준 일곱을 썼습니다. 명령으로 못 가리는 것 하나는 **불가**로 적고 왜인지 붙였습니다 |
| 6. 이슈 제목이 못 박은 배치는 `pytest`를 즉시 빨갛게 만든다 | 고쳤습니다. `tests/unit/harness_loop/`에 둡니다 — 마커가 자동으로 붙고 `pyproject.toml`·`conftest.py`·규칙 테스트를 하나도 안 건드립니다. 이슈 제목은 이 세션에 Linear 도구가 없어 못 고쳤고 보고로 넘깁니다 |
| 7. 특성화 테스트가 죽은 분기와 틀린 주석을 굳힌다 | 부분만 고쳤습니다. 지적된 죽은 것 둘(`unattended`가 항상 `False`, `_HARNESS_PREFIXES`의 없는 경로)은 전부 `land.py`에 있고 이번 범위 밖입니다. 하중을 안 받는 `extract_pr_url`·`build_prompt`도 뺐습니다. 남긴 24건은 전부 인자 주입으로 재현되는 도달 가능한 분기라서 "이렇게 동작해야 한다"로 적을 수 있습니다 |
| 8. "게이트 때문에 최상위에 둬야 한다"는 걱정은 안 문다 | 반박이 맞습니다. 배치 근거로 게이트를 쓰지 않고 규칙 테스트만 봤습니다. 훅이 v004에서 사실상 no-op이라는 것과 `_HARNESS_PREFIXES`의 죽은 경로는 「걸쳐 있는 것」에 한 줄로 남기고 후속 이슈로 넘깁니다 |
