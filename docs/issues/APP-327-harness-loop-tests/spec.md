# 마커 없이 도는 tests/harness_loop

**종류**: 구현

무인 루프를 돌리는 `scripts/harness_loop/`는 1,001줄인데 지금 이 코드에 닿는 테스트는
8개뿐이다. 나머지 674줄(테스트 37개)은 APP-298이 폴더째 지웠고, 그 폴더가 `tests/` 최상위에
있어서 같은 커밋이 들여온 마커 규칙과 부딪혔다. 지금 이 코드는 고쳐도 아무도 안 잡는다.

## 지금 어떻게 생겼나

### 대상 코드

| 경로 | 지금 하는 일 | 줄 |
|---|---|---|
| `scripts/harness_loop/__main__.py` | `work`·`run-one`·`land` 서브커맨드. `work()`가 Todo 큐를 소진하고 실패한 이슈를 Todo로 되돌린다. `LinearPort` Protocol이 여기 산다 | 210 |
| `scripts/harness_loop/worker.py` | 이슈 1건 = worktree 1개. `build_prompt`·`add_worktree`·`run_issue`, 마지막 줄에서 `extract_pr_url`로 PR URL을 뽑는다 | 265 |
| `scripts/harness_loop/land.py` | `open_dev_prs`로 PR을 찾고 `review_clean`으로 판정해 squash merge, Done 전이, 원장 커밋 | 318 |
| `scripts/harness_loop/linear.py` | Linear GraphQL 클라이언트. `LinearClient(api_key=…, transport=…)`, `Issue` dataclass, `LinearError` | 202 |

`61a6548`(APP-298) 이후 이 네 파일에 커밋이 하나도 없다. 지워진 테스트가 겨누던 대상이
그대로라는 뜻이다.

### 테스트가 닿는 곳

```mermaid
flowchart LR
    CLI["`CLAUDE.md`가 안내하는 진입점<br/>work · run-one · land"] --> M
    subgraph 사각지대["테스트가 하나도 안 닿는다 · 995줄"]
        M["진입점<br/>`scripts/harness_loop/__main__.py`"]
        W["워커<br/>`scripts/harness_loop/worker.py`"]
        LI["Linear 클라이언트<br/>`scripts/harness_loop/linear.py`"]
        L2["merge 판정 · 실행<br/>`scripts/harness_loop/land.py`"]
    end
    M --> W
    M --> LI
    M --> L2
    L2 --> LI
    T["`tests/unit/rules/test_squash_naming.py`<br/>8개, 실행 확인함"] -.->|"`squash_subject`·`squash_body` 둘만"| L2
```

`grep`으로 확인한 부르는 쪽은 문서와 skill 문자열뿐이다. `CLAUDE.md`의 명령어 절,
`harness/v003-2026-07-25/skills/harness-work/SKILL.md`,
`harness/v003-2026-07-25/agents/harness-workflow-engineer.md`가 모듈 이름을 문자열로 적는다.
v004 쪽(`harness/v004-2026-08-01/lib/agent.sh`)에는 이 모듈을 부르는 곳이 없다.
`.github/workflows/ci.yml`은 `uv run pytest`를 통째로 한 번 돌리고,
`harness/v004-2026-08-01/workflows/checks/stages/40-pytest.sh`도 마찬가지다. 그래서 테스트를
어디에 두든 두 곳 다 자동으로 집는다.

### 이미 되어 있는 것

- **마커를 붙이는 기구가 이미 있다.** `tests/conftest.py`의 `pytest_collection_modifyitems`가
  경로 `parts` 어디에든 `MARKERS`의 폴더 이름이 있으면 그 마커를 붙인다. `tests/unit/` 아래에
  두면 `unit`이 저절로 붙고 표를 안 고쳐도 된다
- **지워진 674줄은 git에 그대로 있다.** `61a6548^` 트리에서 꺼낸다. 새로 쓰는 게 아니라
  옮기는 일이다
- **네트워크를 끊는 방식도 그 안에 이미 있었다.** `httpx.MockTransport`를 `LinearClient`의
  `transport=`로 넣고, `LinearPort`를 구현한 `FakeLinear` 클래스를 테스트가 직접 들고 있다
- **import 경로가 열려 있다.** `pyproject.toml`의 `pythonpath = ["."]`와
  `scripts/harness_loop/__init__.py` 덕에 `from scripts.harness_loop… import …`가 지금도 된다.
  `asyncio_mode = "auto"`라 `async def test_…`에 데코레이터도 필요 없다
- 테스트 폴더는 전부 `__init__.py`를 갖는 패키지다. `tests/unit/rules/__init__.py`가 있다

지워진 것의 내역이다. 파일 이름을 백틱에 넣지 않는 이유는 지금 없는 경로여서다.

| 지워진 파일 | 무엇을 봤나 | 개수 |
|---|---|---|
| test_main.py | 큐 소진, limit, runner 예외 격리, 큐 조회 실패 보고, claim 순서·False·예외 | 10 |
| test_linear.py | 우선순위 정렬, 필터 고정, 페이지네이션, claim 전이, LinearError | 8 |
| test_worker.py | 프롬프트 필수 지시, PR URL 추출, worktree 실패 격리·일련번호, 브랜치 이어받기 | 13 |
| test_land.py | 하네스 경로 감지, 브랜치→식별자, squash 본문, 리뷰 통과 판정, 외부인 댓글 무시 | 6 |

### 이 자리를 건드리면 같이 깨지는 것

- **최상위 `tests/harness_loop/`로 되살리면 `tests/unit/rules/test_markers.py`가 즉시
  빨개진다.** `test_모든_계층_폴더에_마커가_있다`가 `최상위 폴더 - {factories, doubles} ⊆
  MARKERS`를 단언하는데 `harness_loop`는 어느 쪽에도 없다. 반대로 `MARKERS`에 항목을 더하면
  `test_계층_폴더가_비어_있지_않다`와 `test_마커가_pyproject에_선언돼_있다`가 `pyproject.toml`의
  `markers` 선언까지 따라오길 요구한다
- **`scripts/harness_loop/land.py`의 `_HARNESS_PREFIXES`에 `tests/harness_loop/`가 아직
  들어 있다.** 지금은 아무 데도 안 닿는 줄이다. 그 경로로 되살리면 이 PR이 하네스 PR로 분류돼
  사람이 PR 번호를 대야 하고, 다른 경로로 되살리면 그 줄이 계속 거짓으로 남는다. 지워진
  test_land.py가 이 문자열을 단언으로 박아둔 것도 같이 걸린다
- **`unit` 아래에 두면 `.env`가 정의한 이름이 전부 지워진다.** `tests/conftest.py`의
  `_ignore_developer_dotenv`가 경로에 `unit`이 있을 때 `monkeypatch.delenv`를 돌린다.
  `LinearClient()`를 인자 없이 만들면 `LinearError`가 난다. 지워진 test_linear.py는
  `api_key`를 명시로 넘겨서 안 걸렸다
- **크기 규칙은 여기까지 안 온다.** `tests/unit/rules/test_code_size.py`가 `tests/paths.py`의
  `SRC`(= `src/`)만 훑는다. `scripts/harness_loop/land.py` 318줄이 250줄 선을 넘지만 아무도
  안 잡는다. 규칙 범위를 넓히면 이 파일이 바로 빨개진다
- **게이트 표가 같이 어긋난다.** `docs/design/gates.md`가 `tests/unit/rules/` 파일을 한 줄씩
  나열한다. 규칙 테스트를 더하거나 옮기면 이 표도 고쳐야 한다
- **차단 집합 둘이 서로 다르다.** `harness/v003-2026-07-25/hooks/block-harness-edits.sh`는
  `harness/`·`.claude/`·`.codex/`·`CLAUDE.md`·`AGENTS.md`만 막는다. `land.py`의
  `_HARNESS_PREFIXES`는 여기에 `scripts/harness_loop/`·`tests/harness_loop/`·`pyproject.toml`을
  더 갖는다. 워커는 `scripts/`와 `tests/`를 고칠 수 있고, 고치면 `land`가 사람에게 물어본다

## 확인 못 한 것

- **이슈 본문을 못 읽었다.** 이 세션에 Linear 도구가 없고 `.env`에 `LINEAR_API_KEY`도 없다.
  제목과 폴더 slug만 안다. **무엇을 요구하는 이슈인지는 설계 단계가 본문을 직접 읽고 정해야
  한다.** 특히 "되살린다"인지 "다시 쓴다"인지, 어디에 두라는 지시가 본문에 있는지 모른다
- **지워진 37개가 지금 코드에 그대로 붙는지 안 돌려봤다.** 대상 네 파일에 커밋이 없다는
  것과 `LinearClient.__init__`·`RunResult`·`Issue`·`build_prompt`·`extract_pr_url` 같은
  이름이 여전히 있다는 것까지만 봤다. 인자 순서나 반환 모양이 그대로인지는 확인 안 했다
- **APP-298이 왜 지웠는지 모른다.** 커밋 메시지에 테스트 삭제 이야기가 없다. PR #80 본문과
  리뷰는 안 읽었다. 마커 규칙과 같은 커밋에 있다는 것은 사실이지만 인과는 추측이다
- **v004가 `scripts/harness_loop/`를 대체하는지 병행하는지 모른다.** v004에서 부르는 곳이
  없다는 것만 확인했다. 대체될 코드라면 테스트를 붙이는 일 자체가 헛일일 수 있다
- **`work`·`land`를 실제로 돌려본 적이 없다.** 키가 없어서 못 돌린다. 그래서 지워진
  테스트가 덮던 범위 밖에 무엇이 있는지, 실제로 자주 깨지는 곳이 어디인지는 코드를 읽어
  짐작한 것뿐이다
- **`tests/doubles/`·`tests/factories/`에 재사용할 대역이 있는지 안 봤다.** 지워진 테스트가
  `FakeLinear`를 파일 안에 직접 들고 있었다는 것만 확인했다

## 하려는 것과 하지 않는 것

## 설계

## 검토한 다른 안

| 안 | 좋은 점 | 안 고른 이유 |
|---|---|---|
| | | |

## 걸쳐 있는 것

| 무엇 | 어떻게 되나 |
|---|---|
| 계약 (`../docs`의 openapi3-ai.yml) | |
| 관측 (Langfuse · 로그) | |
| 비용 (토큰 · 과금되는 실행) | |
| 시크릿 (`toolCredentials` 경로) | |

## 되돌리는 조건

## 성공 기준

- [ ]
