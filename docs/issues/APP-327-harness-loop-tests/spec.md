# 하네스 바깥 루프 테스트

**종류**: 구현

무인 루프가 PR을 스스로 병합하는데, 그 병합을 허가하는 판정 함수에 테스트가 없다.
`scripts/harness_loop/`의 순수 함수 30여 개 중 테스트가 붙은 것은 squash 제목·본문 둘뿐이다.
잘못 고치면 리뷰를 안 통과한 PR이 `dev`에 들어간다.

## 지금 어떻게 생겼나 <!-- surveyor -->

무인 루프는 `scripts/` 밑의 파이썬 패키지 하나다. `heymoa/` 서비스 코드와 분리돼 있고
`pyproject.toml`의 `pythonpath = ["."]`로 import된다.

| 파일 | 지금 무슨 일을 하나 | 부르는 쪽 |
|---|---|---|
| `scripts/harness_loop/__main__.py` | CLI 진입점. `work`가 Linear Todo 큐를 돌며 `run_one`을 반복한다 | `uv run python -m scripts.harness_loop` |
| `scripts/harness_loop/worker.py` | worktree를 만들고 프롬프트를 조립해 워커 세션을 띄운 뒤 PR URL을 회수한다 | `__main__.work` |
| `scripts/harness_loop/land.py` | 열린 PR을 훑어 리뷰 통과 여부를 판정하고 squash 병합한다 | `__main__.main`의 `land` 서브커맨드 |
| `scripts/harness_loop/linear.py` | Linear GraphQL 클라이언트. `Issue` 데이터클래스와 상태 전이 | `__main__`, `land` |
| `tests/unit/rules/test_squash_naming.py` | 지금 있는 유일한 테스트. `squash_subject`·`squash_body`만 본다 | `uv run pytest` |
| `pyproject.toml` | `pythonpath`·`testpaths = ["tests"]`·ruff per-file-ignores(`scripts/harness_loop/**`) | pytest·ruff·mypy |

**이슈가 요구하는 것이 이미 절반쯤 되어 있다.** 테스트가 아예 없는 게 아니라
`test_squash_naming.py`가 6개 케이스로 두 함수를 덮고 있다. 형식(한글 테스트명,
`pytest.mark.parametrize`, docstring에 왜 이 케이스인지)도 이미 정해져 있어서
새 테스트는 그 형식을 이어 쓰면 된다.

덮이지 않은 순수 함수들이다. 전부 인자만 받아 값을 돌려주는 것이라 대역이 필요 없다.

- `land.py`: `review_clean`(병합 허가 판정 — 결과 줄·전체 범위·SHA 일치 셋을 본다),
  `pr_touches_harness`, `identifier_from_branch`, `build_done_comment`
- `worker.py`: `extract_pr_url`(마지막 줄만 본다), `worktree_path`, `next_attempt`, `build_prompt`

**여기를 건드리면 같이 깨지는 것.** `land.py`의 `_HARNESS_PREFIXES`에는
`scripts/harness_loop/`와 `tests/harness_loop/`가 들어 있다. 즉 이 이슈가 만드는 테스트
파일 자체가 어디에 놓이냐에 따라 "하네스를 건드린 PR"로 분류되어 무인 자동 병합이
막힌다. `tests/unit/rules/`에 놓으면 안 막히고, `tests/harness_loop/`에 놓으면 막힌다.
`_HARNESS_PREFIXES`에 `pyproject.toml`도 있어서 설정을 함께 고치면 어디에 놓든 막힌다.

```mermaid
flowchart LR
    Q[Linear Todo 큐] --> W["`worker.py`<br/>워크트리·프롬프트·PR 회수"]
    W --> PR[열린 PR]
    PR --> L["`land.py`<br/>review_clean 판정"]
    L -->|통과| M[dev로 squash 병합]
    L -->|하네스 건드림| H[사람 확인]

    T["`test_squash_naming.py`<br/>squash 제목·본문만"] -.덮는다.-> L

    style L fill:#fdd
```

붉은 칸이 무인 병합을 허가하는 자리이고, 점선이 지금 있는 유일한 테스트가 닿는 범위다.
`review_clean`·`extract_pr_url`은 점선 밖이다.

## 확인 못 한 것 <!-- surveyor -->

- **이슈 본문을 못 읽었다.** 이 세션에 Linear 도구가 붙어 있지 않다(`mcp__linear__get_issue`,
  `mcp__plugin_linear_linear__get_issue` 둘 다 없는 도구로 거절됨). 이슈 제목·할 일 체크박스·
  성공 기준을 확인하지 못했고, 위 "종류: 구현"과 문제 정의는 코드에서 역추정한 것이다.
  슬러그 `harness-loop-tests`는 이전 실행 로그(`.harness/runs/64/64.log`)에서 가져왔다.
  **설계 단계는 이슈 본문을 먼저 확인하고 범위가 맞는지 대조해야 한다.**
- 이 이슈가 파이썬 쪽만 말하는지, `harness/current/lib`의 셸 코드(`assert.sh`·`run.sh` 등)
  테스트까지 말하는지 모른다. 셸 쪽은 `tests/unit/rules/test_shell_size.py`가 크기만 보고
  동작은 아무도 안 본다. 범위에 들어가는지는 이슈 본문이 정한다.
- `__main__.py`와 `linear.py` 본문은 함수 시그니처만 훑었고 전체를 읽지 않았다.
  `LinearClient`가 테스트 가능한 모양인지(HTTP 대역을 끼울 자리가 있는지) 확인 못 했다.
- `scripts/harness_loop/__init__.py`의 docstring이 가리키는 설계 문서
  (docs/issues/APP-151-self-improving-harness-loop/spec.md)가 실재하지 않는다.
  링크가 깨진 것인지 문서가 다른 이름으로 옮겨간 것인지 확인 못 했다.
- `land.py`의 `_ROUND_SHA_RE`·`_FINDING_RE`가 실제 codex 리뷰 코멘트와 맞는지는
  실제 PR 코멘트를 안 봐서 모른다. 테스트 픽스처로 쓸 진짜 코멘트 본문이 필요하다.
- 커버리지 도구(`pytest-cov`)가 설치돼 있는지, 성공 기준을 커버리지 수치로 걸 수 있는지
  확인 못 했다.

## 하려는 것과 하지 않는 것 <!-- designer -->

## 설계 <!-- designer -->

```mermaid
flowchart LR
    A[바뀐 뒤] --> B[여기]
```

## 검토한 다른 안 <!-- designer -->

| 안 | 좋은 점 | 안 고른 이유 |
|---|---|---|
| | | |

## 어떻게 검증하나 <!-- designer -->

| 계층 | 무엇으로 | 대역인가 실물인가 |
|---|---|---|
| | | |

## 테스트 케이스 <!-- designer -->

| # | 무엇을 넣으면 | 무엇이 나와야 하나 | 갈래 |
|---|---|---|---|
| 1 | | | 정상 |
| 2 | | | 경계 |
| 3 | | | 실패 |

## 걸쳐 있는 것 <!-- designer -->

| 무엇 | 어떻게 되나 |
|---|---|
| 계약 (`../docs`의 openapi3-ai.yml) | |
| 관측 (Langfuse · 로그) | |
| 비용 (토큰 · 과금되는 실행) | |
| 시크릿 (`toolCredentials` 경로) | |

## 되돌리는 조건 <!-- designer -->

## 성공 기준 <!-- designer -->

- [ ] — ``
