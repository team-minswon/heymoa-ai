# 마커 없이 도는 tests/harness_loop

무인 루프를 돌리는 `scripts/harness_loop/`는 1,001줄인데, 지금 이 코드에 닿는 테스트는
`tests/unit/rules/test_squash_naming.py`의 8개뿐이다. 나머지 674줄(테스트 37개)은
APP-298이 `tests/harness_loop/` 폴더째 지웠다. 그 폴더는 `tests/` 최상위에 있어서
마커가 안 붙었고, 같은 커밋이 마커 규칙을 들여왔다.

## 지금 어떻게 생겼나

### 건드리게 될 파일

| 경로 | 지금 하는 일 |
|---|---|
| `scripts/harness_loop/__main__.py` | `work`·`run-one`·`land` 서브커맨드. `work()`가 Todo 큐를 소진하고 실패 이슈를 Todo로 되돌린다. 210줄 |
| `scripts/harness_loop/worker.py` | 이슈 1건 = worktree 1개. 프롬프트를 짓고 SDK 세션을 돌리고 마지막 줄에서 PR URL을 뽑는다. 265줄 |
| `scripts/harness_loop/land.py` | 리뷰 통과 PR을 찾아 squash merge하고 Done으로 옮기고 원장을 커밋한다. 318줄 |
| `scripts/harness_loop/linear.py` | Linear GraphQL 클라이언트. `todo_issues`·`claim`·`set_state`·`comment`. 202줄 |
| `tests/conftest.py` | `MARKERS`(폴더→마커 표)와 `pytest_collection_modifyitems`가 경로에서 마커를 자동으로 붙인다 |
| `tests/unit/rules/test_markers.py` | `tests/` 최상위 폴더와 `MARKERS`를 양방향으로 대조한다 |
| `tests/unit/rules/test_squash_naming.py` | `squash_subject`·`squash_body`만 본다. harness_loop에 닿는 유일한 테스트 |
| `pyproject.toml` | `addopts = "--strict-markers -m 'not eval'"`, `markers` 4종, `pythonpath = ["."]`, ruff의 `scripts/harness_loop/**` per-file-ignores |

### 무엇이 무엇을 부르나

```mermaid
flowchart LR
    CLI["`uv run python -m scripts.harness_loop`<br/>work · run-one · land"] --> M
    subgraph 사각지대["테스트가 하나도 안 닿는다 · 677줄"]
        M["진입점<br/>`scripts/harness_loop/__main__.py`"]
        W["워커<br/>`scripts/harness_loop/worker.py`"]
        LI["Linear<br/>`scripts/harness_loop/linear.py`"]
    end
    M --> W
    M --> LI
    M --> L["merge<br/>`scripts/harness_loop/land.py`"]
    L --> LI
    L --> W
    T["`tests/unit/rules/test_squash_naming.py`"] -.->|"함수 둘만 본다"| L
```

부르는 쪽은 `grep`으로 확인한 것만 적는다. `CLAUDE.md`의 명령어 절,
`harness/v003-2026-07-25/skills/harness-work/SKILL.md`,
`harness/v003-2026-07-25/agents/harness-workflow-engineer.md`가 `scripts.harness_loop`를
문자열로 부른다. v004 쪽(`harness/v004-2026-08-01/lib/agent.sh`)과 CI
(`.github/workflows/ci.yml`)에는 이 모듈을 부르는 곳이 없다. CI는 `uv run pytest`를
통째로 한 번 돌린다.

### 지워진 것이 무엇이었나

`61a6548`(APP-298)이 `tests/harness_loop/`의 네 파일을 지웠다. 674줄, 테스트 37개다.

| 지워진 파일 | 무엇을 봤나 | 개수 |
|---|---|---|
| test_main.py | 큐 소진, limit, runner 예외 격리, 큐 조회 실패 보고, claim 순서·False·예외 | 10 |
| test_linear.py | 우선순위 정렬, 필터 고정, 페이지네이션, claim 전이, LinearError | 8 |
| test_worker.py | 프롬프트 필수 지시, PR URL 추출 4종, worktree 실패 격리·일련번호, 브랜치 이어받기 | 13 |
| test_land.py | 하네스 경로 감지, 브랜치→식별자, squash 본문, 리뷰 통과 판정, 외부인 댓글 무시 | 6 |

같은 커밋이 `tests/unit/rules/test_markers.py`를 새로 넣었다. 둘이 한 커밋에 있다는
것은 사실이고, 마커 규칙 때문에 지웠는지는 커밋 메시지에 안 적혀 있다.

### 이미 있는 것

- **마커를 붙이는 기구는 이미 있다.** `tests/conftest.py`의
  `pytest_collection_modifyitems`가 경로의 `parts` 어디에든 `MARKERS`의 폴더 이름이
  있으면 그 마커를 붙인다. `tests/unit/` 아래에 두면 `unit`이 자동으로 붙는다.
  새 마커도 새 표 항목도 필요 없다
- **지워진 674줄은 git에 그대로 있다.** `61a6548^` 트리에서 꺼낼 수 있다.
  새로 쓰는 것이 아니라 옮기는 일이다
- **네트워크 대역 방식도 이미 그 안에 있었다.** `httpx.MockTransport`와
  `LinearClient(api_key="k", transport=…)`, 그리고 `LinearPort`를 구현한 `FakeLinear`
- **import 경로는 열려 있다.** `pyproject.toml`의 `pythonpath = ["."]`와
  `scripts/__init__.py`·`scripts/harness_loop/__init__.py`가 있어서
  `from scripts.harness_loop… import …`가 지금도 된다
- `asyncio_mode = "auto"`라 `async def test_…`에 데코레이터가 필요 없다

### 밟으면 비싼 것

- **최상위 `tests/harness_loop/`로 되살리면 `tests/unit/rules/test_markers.py`가 즉시
  빨개진다.** `test_모든_계층_폴더에_마커가_있다`가
  `최상위 폴더 - {factories, doubles} ⊆ MARKERS`를 단언한다. `harness_loop`는 둘 중
  어디에도 없다
- **`scripts/harness_loop/land.py`의 `_HARNESS_PREFIXES`에 `tests/harness_loop/`가 아직
  들어 있다.** 지금은 아무 데도 안 닿는 줄이다. 그 경로로 되살리면 이 PR이 `land`의
  자동 발견에서 빠져 사람이 PR 번호를 대야 하고, 다른 경로로 되살리면 그 줄이 계속
  거짓으로 남는다
- **`unit` 아래에 두면 `.env` 키가 지워진다.** `tests/conftest.py`의
  `_ignore_developer_dotenv`가 경로에 `unit`이 있을 때 `.env`가 정의한 이름을 전부
  `delenv`한다. `LinearClient()`를 인자 없이 만들면 `LinearError`가 난다. 지워진
  test_linear.py는 `api_key`를 명시로 넘겨서 안 걸렸다
- **크기 규칙은 여기까지 안 온다.** `tests/unit/rules/test_code_size.py`가
  `tests/paths.py`의 `SRC`(= `src/`)만 훑는다. `scripts/harness_loop/land.py` 318줄이
  250줄 선을 넘지만 아무도 안 잡는다
- 게이트 목록은 `docs/design/gates.md`에 한 벌로 있다. 규칙 테스트를 더하거나 옮기면
  이 표도 같이 어긋난다
- 편집 차단 hook(`harness/v003-2026-07-25/hooks/block-harness-edits.sh`)은
  `harness/`·`.claude/`·`.codex/`·`CLAUDE.md`·`AGENTS.md`만 막고 `tests/`·`scripts/`·
  `pyproject.toml`은 안 막는다. hook의 차단 집합과 `scripts/harness_loop/land.py`의
  `_HARNESS_PREFIXES`가 서로 다르다

### 확인 못 한 것

- **이슈 본문을 못 읽었다.** 이 세션에 Linear 도구가 없고 `.env`에 `LINEAR_API_KEY`도
  없다. 제목("마커 없이 도는 tests/harness_loop")과 상태(Todo)만 확인했다.
  **무엇을 요구하는 이슈인지는 `planner`가 본문을 직접 읽고 정해야 한다**
- 제목이 현재형인데 `tests/harness_loop/`는 지금 없다. 이슈를 쓴 시점의 인식인지,
  되살릴 때를 말하는 것인지 모른다
- APP-298이 그 네 파일을 왜 지웠는지 — 마커 규칙과의 충돌 때문인지, 다른 이유인지.
  PR #80 본문과 리뷰는 안 읽었다
- 지워진 37개가 지금 코드에 그대로 붙는지. `scripts/harness_loop/worker.py`와
  `scripts/harness_loop/land.py`는 그 뒤로도 바뀌었고 실제로 돌려보지는 않았다
- v004 워크플로가 `scripts/harness_loop/`를 대체하는지 병행하는지. v004 쪽에서 부르는
  곳은 없다는 것만 확인했다
