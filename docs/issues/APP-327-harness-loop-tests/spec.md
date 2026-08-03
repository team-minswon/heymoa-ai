# 마커 없이 도는 tests/harness_loop

**종류**: 구현

이슈는 `tests/unit/rules/test_markers.py`가 `dev`에서 빨갛고 원인이 `tests/harness_loop`가
`tests/conftest.py`의 `MARKERS`에 없어서라고 적는다. 그런데 지금 트리에 그 폴더가 없고
검사도 초록이다. 무엇이 사실인지부터 아래에 적는다.

## 지금 어떻게 생겼나 <!-- surveyor -->

**이슈의 전제가 지금 코드와 맞지 않는다.** 셋을 확인했다.

- `tests/` 직속 폴더는 `unit` · `integration` · `e2e` · `evaluation` · `factories` ·
  `doubles` 여섯뿐이다. `harness_loop`는 없다
- `uv run pytest tests/unit/rules/test_markers.py -q` → `8 passed`. 이슈가 실패한다고
  적은 `test_모든_계층_폴더에_마커가_있다`도 통과한다
- 그 폴더는 APP-298 커밋 `61a6548`이 지웠다 (`git show --stat 61a6548 -- tests/harness_loop`:
  `test_main.py` 230 · `test_linear.py` 213 · `test_worker.py` 144 · `test_land.py` 87,
  합 674줄 삭제). `git log --oneline origin/dev -- tests/harness_loop`의 맨 위가 그 커밋이므로
  `dev`에도 그 폴더는 없다

그래서 실제 상태는 "마커 없이 도는 테스트가 있다"가 아니라 **"드라이버를 덮는 테스트가
거의 없다"**이다. 건드릴 자리는 다음이다. 전부 열어보고 적었다.

- `scripts/harness_loop/__main__.py` (210줄) — `work` · `run-one` · `land` 서브커맨드.
  `work(runner=…)`(33~39행) · `run_one(runner=…)`(102~109행)가 러너를 인자로 받는다
- `scripts/harness_loop/worker.py` (265줄) — 이슈 1건 = worktree 1개. `_PROMPT`로 프롬프트를
  짓고 SDK 세션을 돌린다. `_git`(116행)이 `subprocess.run`을 직접 부른다
- `scripts/harness_loop/land.py` (318줄) — 리뷰 통과 PR을 squash merge하고 Done으로 옮긴다.
  `_HARNESS_PREFIXES`(23~32행)와 `pr_touches_harness`(37~38행)가 하네스 편집 PR을 걸러낸다.
  `_gh`(97~98행) · `_git`(101행)이 `subprocess.run`을 직접 부르고, `land()`(200행)는
  `client` · `repo_root` · `prs` · `unattended` 넷만 받는다
- `scripts/harness_loop/linear.py` (202줄) — Linear GraphQL 클라이언트.
  `LinearClient.__init__`(62행)이 `api_key`와 `transport`를 인자로 받고, 키가 없으면
  64행에서 `load_dotenv()`로 `.env` 파일을 직접 읽는다
- `tests/conftest.py` (139줄) — `MARKERS`(19~24행: 폴더 이름 → 마커 이름)와
  `pytest_collection_modifyitems`(36~42행)가 경로의 `parts`에서 폴더 이름을 찾아 마커를
  자동으로 붙인다. `_ignore_developer_dotenv`(45~78행)는 경로에 `unit`이 있을 때만
  `.env`가 정의한 이름을 `os.environ`에서 지운다
- `tests/unit/rules/test_markers.py` (60줄) — `tests/` 직속 폴더와 `MARKERS`를 양방향으로
  대조한다(32 · 37행). 예외는 `SHARED = {"factories", "doubles"}`(17행)뿐이고,
  `test_계층_폴더가_비어_있지_않다`(57~60행)는 `MARKERS`의 키만 parametrize한다
- `tests/unit/rules/test_squash_naming.py` (49줄) — `squash_subject` · `squash_body`만 본다.
  `scripts/harness_loop/`에 닿는 유일한 테스트다
- `pyproject.toml` — `addopts = "--strict-markers -m 'not eval'"`(121행),
  `markers` 4종(124~129행), `testpaths = ["tests"]`. 84행 ruff per-file-ignores가
  `scripts/harness_loop/**`를 따로 다룬다
- `harness/v004-2026-08-01/workflows/work/stages/30-build.sh` (11행) — `wf build`를 부른다.
  `workflows/`는 `build` · `checks` · `design` · `diagnose` · `ideate` · `pick` · `review` ·
  `work` 여덟이다 (`build`는 `.gitignore`의 `build/` 한 줄에 삼켜졌다가 커밋 `2dde05b`가 되살렸다)
- `docs/issues/APP-323-harness-v004-skeleton/diagnosis.md` — `scripts/harness_loop/` 1,001줄을
  **버린다**고 적는다

이미 되어 있는 것이다.

- **마커를 붙이는 기구가 이미 있다.** `tests/unit/` 아래에 두면 `unit`이 자동으로 붙고
  `MARKERS`도 `pyproject.toml`도 안 건드린다
- **지워진 674줄은 git에 남아 있다.** 새로 쓰는 것이 아니라 꺼내는 일이 될 수 있다
- **import 경로가 열려 있다.** `scripts/__init__.py`가 있어서
  `from scripts.harness_loop.land import …`가 지금도 된다 (`test_squash_naming.py` 11행이 증거다)

이 자리를 건드리면 같이 깨지는 것이다.

- **`tests/` 직속으로 폴더를 되살리면** `test_모든_계층_폴더에_마커가_있다`가 즉시 빨개진다.
  마커를 신설하면 `test_마커가_pyproject에_선언돼_있다`가 `pyproject.toml`에 줄 하나를,
  `test_계층_폴더가_비어_있지_않다`가 그 폴더에 `test_*.py`를 요구한다
- **`.env` 의존은 `LinearClient`에 안 걸린다.** `_ignore_developer_dotenv`가 `unit`에서 키를
  지워도 `linear.py` 64행이 `load_dotenv()`로 `.env` 파일을 다시 읽는다.
  `api_key=` · `transport=`를 주입해야 `.env`와 무관해진다
- **`gh`와 `git`은 갈아끼울 수 없다.** `land.py` 97~102행과 `worker.py` 116~117행이 모듈 안에서
  `subprocess.run`을 직접 부른다. `land()`를 덮으려면 사설 이름 `_gh`를 monkeypatch해야 한다
- **`land.py`가 `tests/harness_loop/`를 이미 알고 있다**(30행). 그 경로를 되살리든 아니든
  `scripts/harness_loop/`(29행)와 `pyproject.toml`(31행)이 목록에 있어서 이 이슈의 PR은
  어차피 하네스 편집으로 분류된다

```mermaid
flowchart LR
    I["이슈가 말하는 것<br/>마커 없는 폴더가 있다"] -.->|"폴더가 없다"| X["실제<br/>`test_markers.py` 8 passed"]
    CLI["`uv run python -m scripts.harness_loop`"] --> M
    subgraph 사각지대["테스트가 안 닿는다"]
        M["진입점<br/>`__main__.py` 210줄"]
        W["워커<br/>`worker.py` 265줄"]
        LI["Linear<br/>`linear.py` 202줄"]
    end
    M --> W
    M --> LI
    M --> L["merge<br/>`land.py` 318줄"]
    L --> LI
    T["`tests/unit/rules/test_squash_naming.py`"] -.->|"함수 둘만"| L
```

## 확인 못 한 것 <!-- surveyor -->

- **이슈가 왜 실패한다고 적혔는지 모른다.** 이슈를 만든 2026-08-01 시점의 `dev`에도
  `61a6548`이 들어 있었다는 것까지만 확인했다. 재현 조건은 모른다. 지운 폴더가 로컬에
  캐시로 남아 있던 경우를 의심하지만 확인하지 못했다. **설계가 먼저 재현을 시도해야 한다**
- **이 이슈가 드라이버 존치를 전제하는지 모른다.** `docs/issues/APP-323-harness-v004-skeleton/diagnosis.md`는
  버린다고 적는데 그 결정이 ADR로는 없다 (`docs/decisions/` 10장 어디에도 없다).
  이슈 댓글은 못 읽었다 — `list_comments` 권한이 이 세션에 없다
- **APP-298이 674줄을 왜 지웠는지 모른다.** 커밋 메시지에 이유가 없고 PR #80 본문은 안 읽었다
- **지워진 테스트가 지금 코드에 그대로 붙는지 모른다.** 파일 목록과 줄 수만 확인했고
  되돌려 돌려보지는 않았다
- **드라이버가 지금 실제로 도는지 모른다.** `work`를 돌려보지 않았다
- **`wf build`가 실제로 붙는지 확인 안 했다.** `workflows/build/`가 트리에 있는 것까지만 봤고
  `bin/wf`의 해석 경로는 안 읽었다
- **하네스 편집 게이트가 v004에서 실제로 무는지 모른다.** `land()`가 v004 어느 단계에서도
  안 불린다는 것까지만 봤다

## 하려는 것과 하지 않는 것 <!-- designer -->

이슈 제목이 말하는 상태는 없다. 그러니 "마커를 붙인다"가 아니라 **드라이버 중에서
v004가 지금 부르는 것에만 단위 테스트를 되살린다**로 범위를 다시 잡는다.
존치 여부를 파일 단위로 못 박는 것이 이 이슈의 절반이다.

| 파일 | 지금 처지 | 이번에 |
|---|---|---|
| `scripts/harness_loop/linear.py` | v004 `issue-writer`가 CLI로 쓴다 (`AGENT.md` 44행) | 테스트를 붙인다 |
| `scripts/harness_loop/__main__.py`의 `work` · `run_one` | v004에 큐 소진 단계가 없어 이것이 유일한 무인 큐 드라이버다 | 테스트를 붙인다 |
| `scripts/harness_loop/land.py` | v004 `workflows/*/about` 여덟 어디에도 land 단계가 없다 | 안 붙인다 |
| `scripts/harness_loop/worker.py` | SDK 세션과 `git` 실행이 본체다 | 안 붙인다 |

끝나는 조건은 셋이다. ① `tests/unit/harness_loop/`가 생기고 그 안의 테스트가
네트워크·subprocess 없이 통과한다. ② 그 테스트가 `unit` 마커로 잡힌다.
③ 위 표의 존치 판단이 ADR 한 장으로 남는다.

**하지 않는 것.**

- `land()`·`review_clean`·`_round_bodies`를 안 덮는다. 판정기가 bash 게이트와 이중이고
  (`workflows/review/gates/clean.sh`), `gh`·`git` 이음매가 없어 부르면 진짜 명령이 나간다
- `worker.run_issue`·`build_prompt`·`extract_pr_url`을 안 덮는다. 성공 판정은 이미
  `_pr_url_from_branch`로 옮겨갔고 프롬프트는 v004가 대체하는 중이다
- `scripts/harness_loop/`를 지우지 않는다. 삭제는 이 이슈보다 크고 ADR이 먼저다
- 커버리지 도구를 안 들인다. 성공 기준은 파일·마커·grep으로 판정한다
- `pyproject.toml`·`tests/conftest.py`·`tests/unit/rules/`를 안 고친다
- 이슈 제목은 이 세션에서 못 고친다 (Linear 도구가 없다). 보고로 넘긴다

## 설계 <!-- designer -->

`tests/unit/` 아래에 두면 `conftest.py`의 `pytest_collection_modifyitems`가 `unit`을
자동으로 붙이고 규칙 테스트를 하나도 안 건드린다. 새 마커도 `pyproject.toml` 한 줄도 필요 없다.
테스트는 이미 열려 있는 이음매 셋만 쓴다.

```mermaid
flowchart LR
    subgraph 새로["`tests/unit/harness_loop/` — 마커 자동"]
        T1["`test_linear.py`"]
        T2["`test_work_loop.py`"]
    end
    subgraph 덮는다["v004가 지금 부른다"]
        LI["Linear 클라이언트<br/>`linear.py`"]
        WK["큐 소진 루프<br/>`__main__.work` · `run_one`"]
    end
    subgraph 안덮는다["이번엔 안 덮는다"]
        LD["merge flow<br/>`land.py`"]
        WR["워커 세션<br/>`worker.py`"]
    end
    T1 -->|"`transport=` · `api_key=`"| LI
    T2 -->|"가짜 `LinearPort` · `runner=`"| WK
    LD -.->|"이음매가 없다"| X["부르면 진짜 gh·git이 나간다"]
    WR -.-> X
    ADR["ADR 한 장<br/>`docs/decisions/`"] -.->|"폐기 예정으로 못 박는다"| 안덮는다
```

## 검토한 다른 안 <!-- designer -->

| 안 | 좋은 점 | 안 고른 이유 |
|---|---|---|
| 지운 674줄(`61a6548^`)을 그대로 되살린다 | 제일 짧다. 이미 통과했던 코드다 | `test_land.py`·`test_worker.py`가 섞여 있고 `_gh` 사설 이름 monkeypatch까지 딸려 온다. 지금 죽은 분기도 같이 굳는다 |
| `tests/harness_loop/`(최상위)에 둔다 | 이슈 제목·`_HARNESS_PREFIXES`와 글자가 같다 | `test_markers.py`가 즉시 빨개진다. 빠져나갈 길 셋이 다 막혀 있다 (마커 신설 → `pyproject.toml`까지 번짐) |
| `scripts/harness_loop/`를 통째로 지운다 | APP-323 진단서대로다 | v004가 `linear.py`를 지금 부르고 큐 소진 대체물이 없다. 삭제는 별도 이슈 + ADR이 먼저다 |
| `land()`에 `gh`·`git` 주입 이음매를 내고 덮는다 | merge flow까지 덮인다 | 폐기 예정 파일의 시그니처를 바꾸는 일이고, 판정기가 bash와 이중이라 굳히면 셋이 갈라진다 |
| 커버리지 도구를 들여 기준을 숫자로 잡는다 | 성공 기준이 한 숫자가 된다 | dev group이 늘고 `uv run pytest`를 도는 게이트 전부가 느려진다. 파일·마커·grep으로 충분하다 |

## 어떻게 검증하나 <!-- designer -->

전부 단위다. 통합·e2e를 안 만든다 — 실물을 붙일 대상이 Linear API와 `gh`인데 둘 다
쓰기 부작용이 있다.

| 계층 | 무엇으로 | 대역인가 실물인가 |
|---|---|---|
| adapter (`linear.py`) | 단위 | 대역. `httpx.MockTransport`로 응답을 짜고 `api_key=`를 명시로 넘겨 `.env`를 안 읽게 한다 |
| application 격 (`__main__.work` · `run_one`) | 단위 | 대역. 가짜 `LinearPort`와 가짜 `runner`. SDK 세션(과금)도 subprocess도 안 뜬다 |
| infrastructure (`worker.py`의 `git`·SDK) | 없음 | 안 덮는다. 이음매가 없어서 대역을 못 끼우고 실물은 worktree를 만든다 |
| merge flow (`land.py`) | 없음 | 안 덮는다. 실물이면 PR을 병합하고 원격 `dev`를 민다. 대역이면 사설 이름 monkeypatch라 이름 하나에 조용히 무력해진다 |

```mermaid
sequenceDiagram
    participant T as 테스트
    participant W as 큐 소진 루프<br/>`work()`
    participant P as 가짜 Linear
    participant R as 가짜 runner
    T->>W: 가짜 포트와 runner를 주입
    W->>P: todo_issues → claim
    Note over W,P: claim이 runner보다 먼저 — 과금 전 선점
    W->>R: 이슈 하나
    R-->>W: 예외 또는 실패 결과
    W->>P: set_state("Todo") → ④ 댓글
    Note over W,P: 둘 중 하나가 던져도 나머지가 돈다
    W-->>T: (results, query_failed)
```

## 테스트 케이스 <!-- designer -->

| # | 무엇을 넣으면 | 무엇이 나와야 하나 | 갈래 |
|---|---|---|---|
| 1 | priority 1·4가 섞인 Todo 3건 | priority 오름차순, 같으면 `created_at` 오래된 순 | 정상 |
| 2 | `todo_issues()` 호출 | 요청의 `filter`가 label `heymoa-ai` · state `Todo`로 고정된다 | 정상 |
| 3 | 첫 페이지가 `hasNextPage: true` | `endCursor`를 `after`로 실어 두 번째 페이지까지 합쳐 정렬한다 | 경계 |
| 4 | priority `0`(None)인 이슈 | 정렬 키 5로 맨 뒤에 온다 (0이 falsy라 그냥 두면 맨 앞) | 경계 |
| 5 | state가 `Todo`인 이슈에 `claim()` | `In Progress`로 전이하고 `True` | 정상 |
| 6 | state가 이미 `In Progress`인 이슈에 `claim()` | mutation을 안 보내고 `False` | 경계 |
| 7 | `issueUpdate.success`가 `false` | `LinearError` | 실패 |
| 8 | team states에 `In Progress`가 없다 | `LinearError`, 메시지에 가능한 상태 목록 | 실패 |
| 9 | `issues.nodes`가 빈 응답 | `LinearError("APP-999 이슈를 찾지 못했습니다")` | 실패 |
| 10 | 200이지만 본문에 `errors`가 있다 | `data`를 읽기 전에 `LinearError` | 실패 |
| 11 | HTTP 500 | `httpx.HTTPStatusError`가 그대로 올라온다 | 실패 |
| 12 | `LinearClient(api_key="")` | `LinearError`. `.env` 유무와 무관해야 한다 | 실패 |
| 13 | Todo 2건, runner가 둘 다 성공 | `results` 2건 전부 ok, `query_failed`가 `False` | 정상 |
| 14 | 큐 2건에 `limit=1` | runner가 1회만 불린다 | 경계 |
| 15 | 큐가 비어 있다 | runner 0회, `query_failed`가 `False` | 경계 |
| 16 | runner가 예외를 던진다 | 그 이슈만 ok=False(`detail`에 `runner 예외`)이고 루프는 다음으로 간다 | 실패 |
| 17 | `todo_issues()`가 예외를 던진다 | `query_failed`가 `True` (빈 `results`가 성공으로 보고되면 안 된다) | 실패 |
| 18 | `claim()`이 `False` (다른 run이 선점) | runner 미호출, `results`에 안 세고 `limit`을 안 쓴다 | 실패 |
| 19 | `claim()`이 예외를 던진다 | `results`에 실패 1건, `set_state`·`comment`는 안 부른다 | 실패 |
| 20 | runner가 실패 결과를 준다 | `set_state("Todo")` + ④ 댓글이 불리고 같은 run에서 재선택되지 않는다 | 실패 |
| 21 | 실패 처리 중 `set_state`가 예외를 던진다 | ④ 댓글은 그대로 불린다 | 실패 |
| 22 | 실패 처리 중 `comment`가 예외를 던진다 | `work()`가 죽지 않고 결과를 반환한다 | 실패 |
| 23 | `claim`과 runner 호출 순서를 기록한다 | `claim`이 runner보다 먼저다 (과금 전 선점) | 정상 |
| 24 | `run_one(identifier, title="")` | Linear를 한 번도 안 부르고 합성 Issue의 `title`이 식별자가 된다 | 경계 |

## 걸쳐 있는 것 <!-- designer -->

| 무엇 | 어떻게 되나 |
|---|---|
| 계약 (`../docs`의 openapi3-ai.yml) | 안 닿는다. 드라이버는 서비스 API를 안 부른다 |
| 관측 (Langfuse · 로그) | 안 닿는다. 새 테스트는 로거 설정을 안 건드린다 |
| 비용 (토큰 · 과금되는 실행) | 줄어드는 쪽이다. 가짜 runner라 SDK 세션이 안 뜬다. `-m`을 직접 줄 때 `not eval`을 같이 적는 규칙은 그대로다 |
| 시크릿 (`toolCredentials` 경로) | 안 닿는다. `LINEAR_API_KEY`는 명시 인자로만 넘겨서 `.env`를 안 읽는다 |
| 리뷰 판정기 이중화 | `land.py`의 `review_clean`(PR 코멘트)과 `workflows/review/gates/clean.sh`(`review.md`)가 공통 문자열 없이 갈라져 있다. 이번에 안 건드리고 후속 이슈로 판다 |
| 하네스 편집 게이트 | `_HARNESS_PREFIXES`의 `tests/harness_loop/`는 없는 경로이고 새 자리도 목록에 없다. v004에서는 `land()`가 안 불리고 훅은 `*/harness-loop/*`에서만 발동해 이 게이트가 안 문다. 후속 이슈로 같이 넘긴다 |

## 되돌리는 조건 <!-- designer -->

셋 중 하나가 관측되면 이 범위 결정을 뒤집는다.

| 신호 | 어디서 보나 | 그러면 |
|---|---|---|
| v004에 큐 소진 단계가 생긴다 | `harness/v004-*/workflows/*/about` | `work()` 테스트를 그쪽으로 옮기고 여기 것을 지운다 |
| v004가 `linear.py`를 더는 안 부른다 | `agents/issue-writer/AGENT.md` 44행이 다른 경로를 가리킨다 | 존치 근거가 사라진다. ADR을 `superseded`로 바꾸고 테스트도 같이 지운다 |
| `scripts/harness_loop/`가 삭제된다 | 삭제 PR | `tests/unit/harness_loop/`도 같은 PR에서 지운다. 테스트만 남기지 않는다 |

## 성공 기준 <!-- designer -->

- [ ] `tests/unit/harness_loop/`의 케이스 24건이 통과한다 — `uv run pytest tests/unit/harness_loop -q`
- [ ] 그 테스트에 `unit` 마커가 붙는다 (이슈의 원래 걱정) — `uv run pytest tests/unit/harness_loop -m "unit and not eval" -q` 의 건수가 위와 같다
- [ ] `LINEAR_API_KEY` 없이도 같은 결과다 — `env -u LINEAR_API_KEY uv run pytest tests/unit/harness_loop -q`
- [ ] `land`를 부르는 테스트가 없다 — `! grep -rq "harness_loop.land" tests/unit/harness_loop`
- [ ] 규칙 테스트가 안 깨진다 — `uv run pytest tests/unit/rules -q`
- [ ] 타입과 린트가 통과한다 — `uv run mypy` · `uv run ruff check .`
- [ ] ADR과 색인이 맞는다 — `uv run pytest tests/unit/rules/test_docs_index.py -q`
- [ ] **불가**: `land()`의 merge 경로가 실제로 도는지는 명령으로 못 가린다. 진짜 PR을 병합하고
      원격 `dev`를 밀어야만 관측되기 때문이다. 그래서 이번 범위에서 뺐다
