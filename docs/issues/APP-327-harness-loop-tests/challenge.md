# 마커 없이 도는 tests/harness_loop — 설계 반박

## 무엇을 봤나 <!-- challenger -->

`spec.md`는 이번 회차에도 surveyor 두 절(9~107행)만 차 있고, designer 절 여덟은
109~175행이 템플릿 문구 그대로다. 그래서 공격 대상은 아직 "설계"가 아니라
**설계가 딛고 설 전제**다. 지난 회차에 지적한 워크플로 목록 오류(7개→8개)와
"게이트 때문에 최상위에 둬야 한다"는 서술은 이번 spec에서 고쳐졌다. 그래서 세 각도를 새로 잡았다.

1. **테스트를 붙일 대상이 v004에서 살아 있나.** `harness_loop`를 가리키는 파일 36개를
   전부 grep해서 부르는 자리를 따라갔다. 여기서 제일 비싼 것이 나왔다(반박 1·2).
2. **테스트를 짜면 실제로 무슨 명령이 나가나.** 네 파일의 `subprocess` 호출 자리를
   전부 세고 `land()`의 성공 경로 끝까지 따라갔다(반박 3).
3. **이 레포의 테스트 기구가 이 코드에 걸리나.** `conftest.py`의 방어와 `linear.py`의
   키 로딩을 나란히 놓고 읽었다(반박 4).

읽은 것.

- `docs/issues/APP-327-harness-loop-tests/spec.md` 전체
- `scripts/harness_loop/` 네 파일 전부 — `__main__.py`(210) · `worker.py`(265) ·
  `land.py`(318) · `linear.py`(202)
- `tests/conftest.py`(139) · `tests/unit/rules/test_markers.py`(60) · `tests/**/*.py` 목록
- `pyproject.toml` 전체 — dev group 45~59 · ruff 78~87 · mypy 89~99 · pytest 118~129
- `harness/v004-2026-08-01/` — `workflows/design/gates/{survey,design}.sh` ·
  `workflows/review/gates/clean.sh` · `workflows/design/stages/20-challenge.sh` ·
  `lib/judge.sh` · `hooks/block-harness-edits.sh` · `agents/approver/AGENT.md` ·
  `skills/code-review/SKILL.md` 70~90 · `workflows/*/about` 목록
- `harness/current/workflows/design/gates/survey.sh`(v004의 것과 내용이 같다) ·
  `harness/gates-ledger.tsv`
- `docs/decisions/` 10장 파일명 목록 · `docs/issues/APP-323-harness-v004-skeleton/diagnosis.md` 230~279
- `.harness/runs/design/design.state` · `design.work/decisions.md` · `design.work/survey-rounds`
- `Dockerfile` 13행 · `.env.example` 59행 · `CLAUDE.md` 63행

안 읽은 것은 「안 본 것」에 적었다.

## 반박 <!-- challenger -->

### 1. 폐기가 정해진 코드가 아니라, 폐기도 존치도 아닌 코드에 테스트를 붙인다

- **갈래**: 코끼리
- **심각도**: 치명
- **무엇이 깨지나**: 진단서는 버린다고 적었는데 v004는 아직 이 코드를 두 곳에서 가리킨다.
  즉 "버린다"도 "쓴다"도 지금은 거짓이다. 이 상태에서 테스트가 먼저 들어가면 순서가
  거꾸로가 된다. 테스트가 붙는 순간 그 동작은 지켜야 하는 것이 되고, 폐기는 코드 삭제가
  아니라 계약 파기가 된다. 더 나쁜 것은 **네 파일의 처지가 서로 다르다**는 점이다.
  `linear.py`는 v004 직군이 지금 쓰는 CLI이고, `worker.py`·`__main__.py`는 v004가 대체하는
  중이며, `land.py`는 한 번도 안 돌았다. 「하려는 것」이 이걸 뭉뚱그려 "드라이버를 덮는다"로
  적으면 세 처지에 같은 크기의 테스트가 붙는다.
- **근거**: `docs/issues/APP-323-harness-v004-skeleton/diagnosis.md` 270~273행이
  "**`scripts/harness_loop/` 1,001줄은 버린다**"이고 근거로 "원장 149건 중 46건이 그 코드를
  리뷰해서 나왔고, 그중 21건이 붙은 `land.py`는 한 번도 안 돌았다"를 든다. 그런데 이 결정은
  ADR이 아니다 — `docs/decisions/`는 10장이고 파일명 어디에도 `harness_loop`·`v003`·`v004`가
  없다. 반대로 v004는 이 코드를 아직 참조한다 —
  `harness/v004-2026-08-01/agents/issue-writer/AGENT.md` 44행이
  "`scripts.harness_loop.linear`는 조회·댓글·상태만 됩니다"라고 직군에게 지시하고,
  `harness/v004-2026-08-01/skills/code-review/SKILL.md` 85행이
  "`scripts/harness_loop/land.py`의 `review_clean`이 이 줄을 봅니다"라고 리뷰 형식의
  소비자로 지목한다. `CLAUDE.md` 63행은 `work`에 "v003 무인 루프. v004가 대체하는 중이다"를 단다.
- **어떻게 피하나**: 「하려는 것과 하지 않는 것」이 **파일 단위로** 존치 여부를 못 박는다.
  폐기 쪽이면 이 이슈는 테스트 이슈가 아니라 삭제 이슈이고 제목부터 다시 써야 한다.
  존치 쪽이면 진단서를 뒤집는 것이므로 `docs/decisions/`에 ADR 한 장과 `docs/README.md`
  결정 표 한 줄이 산출물에 들어가야 한다. **이 답은 재조사로 나오지 않는다.**
  `harness/gates-ledger.tsv` 2~4행이 같은 게이트에서 approver가 세 번 연속 "다시 조사"를
  고른 기록이고, 세 회차 동안 이 물음은 그대로다. 레포에 없는 결정은 더 읽어도 안 나온다.

### 2. 리뷰 판정이 두 벌이다. `review_clean`을 특성화하면 안 도는 쪽을 계약으로 만든다

- **갈래**: 코끼리
- **심각도**: 높음
- **무엇이 깨지나**: "리뷰가 깨끗한가"를 판정하는 코드가 지금 둘이고 **읽는 입력도 형식도
  다르다.** v004가 실제로 도는 것은 bash 쪽인데, skill 문서는 아직 python 쪽을 원본 소비자로
  지목한다. 여기서 `review_clean`에 특성화 테스트를 붙이면, 안 도는 판정기의 정규식이
  "리뷰 결과 줄의 계약"으로 굳는다. 그러면 형식을 하나 바꿀 때 bash 게이트·skill 문서·python
  테스트 셋을 같이 고쳐야 하고, 셋이 갈라져도 아무도 못 알아챈다.
- **근거**: `scripts/harness_loop/land.py` 136~157행 `review_clean`은 **PR 코멘트**를 읽고
  `"범위: 전체"` · `- P1·P2 없음` 줄 · `HEAD \`sha\``(127행 `_ROUND_SHA_RE`) 셋을 본다.
  `harness/v004-2026-08-01/workflows/review/gates/clean.sh` 11~13행은 **`review.md` 파일**을
  읽고 `남은 P1·P2**: N`과 `^## 회차 N`을 센다. 공통 문자열이 하나도 없다.
  `land()`를 부르는 자리는 `scripts/harness_loop/__main__.py` 204~206행뿐이고,
  v004 `workflows/*/about` 여덟(`build`·`checks`·`design`·`diagnose`·`ideate`·`pick`·
  `review`·`work`) 어디에도 land 단계가 없다. 그런데
  `harness/v004-2026-08-01/skills/code-review/SKILL.md` 85행은 여전히 `review_clean`을 가리킨다.
- **어떻게 피하나**: 「걸쳐 있는 것」에 이 이중화를 적고, 「하지 않는 것」이 둘 중 무엇을
  덮는지 고른다. 판정기를 하나로 합치는 것은 이 이슈보다 크므로 후속 이슈로 빼는 것이
  자연스럽고, 그렇다면 `review_clean`은 이번 범위에서 빼야 한다.

### 3. 이음매가 없어서, `land()`를 부르는 테스트는 실제 `gh`·`git`을 실행한다

- **갈래**: 호랑이
- **심각도**: 치명
- **무엇이 깨지나**: 이 코드에서 주입 가능한 것은 Linear 하나뿐이다. `gh`와 `git`은 모듈 안에서
  직접 `subprocess.run`을 부르고 인자로 갈아끼울 수 없다. 그래서 `land(client, repo_root, [123])`
  같은 테스트를 짜면 첫 줄부터 진짜 `gh pr view 123`이 나가고, 통과하면 성공 경로 끝에서
  진짜 `gh pr merge --squash --delete-branch`가 나간다. 그 다음엔 레포 **바깥** 경로에
  `git worktree remove --force`가 돌고, 마지막에 `git push origin dev`가 있다. 테스트 한 번이
  PR을 병합하고 개발자 worktree를 지우고 원격 dev를 밀 수 있다. 우회로는 모듈 사설 이름
  `_gh`를 monkeypatch하는 것뿐인데, 그 테스트는 이름 하나만 바뀌어도 조용히 아무것도 안 본다.
- **근거**: 주입 가능한 자리는 넷뿐이다 — `scripts/harness_loop/__main__.py` 24~31행 `LinearPort`,
  33~39행 `work(runner=…)`, 102~109행 `run_one(runner=…)`,
  `scripts/harness_loop/linear.py` 62행 `LinearClient(api_key=…, transport=…)`.
  주입 불가는 이렇다 — `land.py` 97~98행 `_gh`가 `subprocess.run(["gh", *args], …)`를 직접 부르고
  101~104행 `_git`도 같다. `land()`(200행)는 `client`·`repo_root`·`prs`·`unattended` 넷만 받는다.
  실행 순서는 218~227행 `gh pr view` → 278~289행 `gh pr merge --squash --delete-branch` →
  302~306행 `(repo_root.parent / "harness-loop").glob(...)` + `remove_worktree`
  (= `worker.py` 140~141행 `git worktree remove --force`) → 317행 `_commit_ledger` →
  117~121행 `git pull --rebase` · `git commit` · `git push origin dev`. `prs`를 비우면
  209행이 `open_dev_prs`로 진짜 `gh pr list`를 부른다. 사람 게이트는 269행 `input(...)`이라
  stdin까지 대역이 필요하다. `worker.py`도 같다 — 116~120행 `_git`, 162~181행 `gh pr list`.
- **어떻게 피하나**: 「어떻게 검증하나」가 **이음매를 먼저 정한다.** 지금 모습대로 덮을지,
  `gh`·`git` 호출을 인자로 받게 바꾸고 덮을지는 다른 작업이고 크기도 다르다. 정하지 않으면
  「테스트 케이스」는 자동으로 순수 함수 목록이 되고, 그건 이 이슈가 없어도 절반은 있는 것이다
  (`tests/unit/rules/test_squash_naming.py` 11행이 `squash_subject`·`squash_body`를 이미 덮는다).

### 4. `LinearClient` 테스트는 `.env` 때문에 로컬과 CI에서 다르게 돈다

- **갈래**: 호랑이
- **심각도**: 높음
- **무엇이 깨지나**: 가장 먼저 짜게 될 실패 경로 테스트가 "키가 없으면 `LinearError`"인데,
  이게 개발자 머신에서만 빨개진다. `tests/conftest.py`의 방어가 이 경로에 안 걸리기 때문이다.
  conftest는 `os.environ`에서 키를 지우지만 `LinearClient`는 `.env` **파일**을 다시 읽는다.
  그러면 `.env`에 `LINEAR_API_KEY`를 채워 둔 사람에게는 예외가 안 나고, `.env`가 없는 CI에서만
  통과한다. conftest 49~55행이 "CI에는 `.env`가 없으니 초록이고 로컬만 빨간, 가장 나쁜 종류의
  실패"라고 이름 붙인 사고와 방향만 뒤집힌 같은 것이다.
- **근거**: `tests/conftest.py` 73~78행은 `EnvSettings` 하위 클래스의 `env_file`을 끄고,
  경로에 `unit`이 있을 때만 `_dotenv_keys()`가 뽑은 이름을 `monkeypatch.delenv`한다.
  `scripts/harness_loop/linear.py`는 `EnvSettings`를 쓰지 않는다 — 62~67행이
  `api_key is None`이면 `load_dotenv()`를 부르고 `os.environ.get("LINEAR_API_KEY", "")`를 읽는다.
  `load_dotenv()`는 파일을 다시 읽어 `os.environ`에 채우므로 conftest가 지운 이름이 되살아난다.
  `.env.example` 59행이 이 키를 `.env`에 두라고 안내하므로, 드라이버를 쓰는 개발자는 대개 갖고 있다.
- **어떻게 피하나**: 「테스트 케이스」의 이 실패 경로는 `api_key=""`를 명시로 넘겨 판정하도록
  적는다. 인자 없는 생성자를 그대로 부르는 케이스를 쓰려면 `.env` 부재를 만드는 방법을
  「어떻게 검증하나」에 같이 적어야 한다.

### 5. 「성공 기준」을 판정할 명령이 이 레포에 없다

- **갈래**: 호랑이
- **심각도**: 높음
- **무엇이 깨지나**: 목표가 "드라이버를 덮는다"인데 덮였는지를 셀 도구가 없다. 판정 명령을
  못 대면 기준이 "테스트를 짠다"로 내려앉고, 무엇을 안 짰는지 아무도 모른 채 닫힌다.
- **근거**: `pyproject.toml` 45~59행 dev group 열세 개에 커버리지 도구가 없다
  (pytest · ruff · mypy · import-linter · httpx · testcontainers · pytest-asyncio · pyyaml ·
  types-pyyaml · claude-agent-sdk · ragas · langchain-community). 118~129행
  `[tool.pytest.ini_options]`에도 커버리지 설정이 없어 `uv run pytest`는 통과·실패만 낸다.
  설계 게이트가 세는 것도 숫자가 아니라 표의 줄 수다 —
  `harness/v004-2026-08-01/workflows/design/gates/design.sh` 15~17행이
  `grep -cE '^\| *[0-9]+ *\|'`로 테스트 케이스 행을, `'\| *실패 *\|?$'`로 실패 경로 행을 센다.
- **어떻게 피하나**: 셀 수 있는 것으로 기준을 다시 쓰거나(예: 지정한 함수 이름이 테스트에서
  import되는지를 `grep`으로 판정), 도구 도입 자체를 「하려는 것」에 넣는다. 도구를 들이면
  `pyproject.toml`이 바뀌고 `uv run pytest`를 도는 모든 게이트가 같이 느려지므로 그 비용도 적는다.

### 6. 이슈 제목이 못 박은 배치는 `uv run pytest`를 즉시 빨갛게 만든다

- **갈래**: 호랑이
- **심각도**: 보통
- **무엇이 깨지나**: 제목 "마커 없이 도는 tests/harness_loop"는 `tests/` 직속 폴더를 뜻한다.
  그 폴더가 생기는 순간 규칙 테스트가 깨진다. designer가 배치를 고르기 전에 제목이 한쪽을
  정해 놨고, 그쪽이 막힌 길이다.
- **근거**: `tests/unit/rules/test_markers.py` 30~32행이 `assert _folders() - SHARED <= set(MARKERS)`를
  단언하고, `_folders()`(21~27행)는 `_`·`.`로 시작하지 않는 `tests/` 직속 폴더를 전부 집는다.
  `MARKERS`는 `tests/conftest.py` 19~24행의 넷뿐이고 `SHARED`는 `factories`·`doubles` 둘뿐이다.
  빠져나갈 길이 셋 다 막혀 있다 — ① `SHARED`에 넣으면 그 docstring("테스트가 아니라 그들이
  같이 쓰는 것입니다")이 거짓이 된다. ② 마커를 신설하면 `test_마커가_pyproject에_선언돼_있다`
  (40~47행)가 `pyproject.toml` 124~129행에 줄 하나를, `test_계층_폴더가_비어_있지_않다`
  (57~60행)가 그 폴더에 `test_*.py`를 요구한다. ③ `_`로 시작하는 이름(`tests/_harness_loop/`)은
  `_folders()`를 빠져나가지만, `tests/conftest.py` 36~42행이 `MARKERS`의 폴더명만 찾으므로
  마커가 하나도 안 붙는다 — `-m unit`에서 안 잡히면서 기본 실행에는 걸리는, 이 가드가 막으려던
  바로 그 상태가 된다(conftest 25~30행의 과금 111개 사고).
- **어떻게 피하나**: `tests/unit/` 아래에 두면 마커가 자동으로 붙고 규칙 테스트를 하나도
  안 건드린다. 그 배치를 고르면 **이슈 제목도 같이 고쳐야 한다** — 지금 제목은 존재하지 않는
  상태를 가리킨다.

### 7. 특성화 테스트는 코드보다 주석을 먼저 굳힌다. 그 주석이 이미 틀렸다

- **갈래**: 코끼리
- **심각도**: 높음
- **무엇이 깨지나**: "지금 동작을 그대로 옮긴다"는 특성화의 전제인데, 이 코드에는 **도달할 수
  없는 분기와 죽은 항목**이 남아 있다. 그것까지 테스트로 옮기면 무인 머지 게이트가 실제로
  어떻게 도는지가 아니라 주석이 주장하는 모습이 계약이 된다. 되먹임 고리를 끊으려고 만든
  v004가 그 고리의 산물을 굳히는 데 쓰이는 꼴이다.
- **근거**: `scripts/harness_loop/land.py` 257~259행 주석은 "`--unattended`로 끌 수 있지만
  **기본은 켜짐**"이라고 적는데, `unattended`를 켜는 길이 없다. 레포 전체에서 그 이름이 나오는
  코드 자리는 `land.py` 200 · 257 · 260행뿐이고, `__main__.py` 172~178행의 `land` 서브파서에는
  그 플래그가 없으며 206행은 `land(LinearClient(), repo_root, args.prs)`로 셋만 넘긴다.
  즉 `unattended`는 항상 `False`다. 죽은 항목도 있다 — 23~32행 `_HARNESS_PREFIXES`의
  `tests/harness_loop/`(30행)가 가리키는 경로는 지금 트리에 없다.
  성공 판정도 이미 옮겨갔다 — `worker.py` 249~257행에서 판정은 `_pr_url_from_branch`(실제 `gh`
  호출)가 하고, AGENT.md가 "네 회차를 돌았다"고 이름을 댄 `extract_pr_url`(105~113행)은 이제
  실패 메시지의 참고 문자열을 만드는 데만 쓰인다. 하중을 안 받는 자리다.
- **어떻게 피하나**: 「테스트 케이스」에 "지금 이렇게 동작한다"가 아니라 "이렇게 동작해야
  한다"만 적는다. 그러려면 남길 동작과 걷을 동작을 먼저 갈라야 하고, 그 판단은 반박 1의
  존치 여부가 정해진 다음에만 할 수 있다.

### 8. "하네스 편집 게이트를 살리려면 최상위에 둬야 한다"는 걱정은 안 문다

- **갈래**: 종이호랑이
- **심각도**: 낮음
- **무엇이 깨지나**: 안 깨진다. 게이트를 이유로 배치를 정하면 반박 6이 짚은 빨간 길을 이유 없이
  고르게 된다. 배치는 규칙 테스트만 보고 정하면 된다.
- **근거**: 그 게이트는 두 곳인데 지금 둘 다 안 문다. ① `land()`의 판정은 `land()`가 돌아야
  하는데 v004 `workflows/*/about` 여덟 어디에도 land 단계가 없다(반박 2의 근거와 같다).
  ② 실행 중에 막는 훅은 `.claude/settings.json`에 걸려 있지만 발동 조건이
  `harness/v004-2026-08-01/hooks/block-harness-edits.sh` 15~18행
  `case "$PWD" in */harness-loop/*) ;; *) exit 0 ;; esac`이고, 그 경로를 만드는 것은
  `worker.py` 67~69행의 v003 드라이버뿐이다. 지금 이 설계 회차가 도는 워크트리 경로는
  `.heymoa-trees/design-app-327`이라 훅이 첫 줄에서 빠져나간다. 그리고 배치와 무관하게 이
  이슈의 PR은 어차피 `land.py` 29 · 31행(`scripts/harness_loop/` · `pyproject.toml`)에 걸린다.
- **어떻게 피하나**: 배치는 반박 6만 보고 정한다. 다만 훅이 v004에서 영구 no-op이라는 사실은
  「걸쳐 있는 것」에 한 줄로 남긴다. 이 이슈에서 고칠 것인지 후속으로 뺄 것인지만 정하면 된다.

## 안 본 것 <!-- challenger -->

- **Linear의 APP-327 본문과 댓글.** 이 세션에 Linear 도구가 없다. 반박 1이 묻는 "폐기 결정을
  뒤집는 이슈인가"의 답이 거기 있을 수 있다. 있더라도 ADR이 없다는 사실은 남는다.
- **APP-298 커밋 `61a6548`이 지운 674줄의 실물.** `Bash`가 없어 git 트리를 못 연다. 그래서
  "그대로 꺼내 쓰면 되는가"는 판단하지 않았다. 반박 3·7은 되살릴 대상이 아니라 되살릴 자리의
  제약만 근거로 삼았다.
- **`.env`가 이 워크트리에 실제로 있는지.** dotfile을 확인하지 못했다. 반박 4는 `.env.example`
  59행과 `linear.py` 62~67행의 결합만으로 성립하고, `.env`가 없는 머신에서는 안 물린다.
- **훅과 드라이버를 실제로 돌린 결과.** 경로가 안 겹친다는 것은 두 파일을 읽어 확인했지만
  실행하지 않았다. `HARNESS_TREES`를 다르게 걸어 운영하는 환경이 있으면 반박 8의 ②가 달라진다.
- **게이트 스크립트가 회차 사이에 바뀐 경위.** `harness/gates-ledger.tsv` 4행의 물음
  "(되돌리기 0/2회)"는 지금 `workflows/design/gates/survey.sh`의 두 분기 어느 것으로도
  안 만들어지고, `.harness/runs/design/design.work/survey-rounds` 파일을 읽는 코드도 레포에 없다
  (`survey-rounds`·`되돌리기` 둘 다 grep으로 확인). 이 회차 동안 하네스가 고쳐졌다가 되돌아온
  것으로 보이지만 git 이력을 못 봐서 단정하지 않는다. 이 이슈의 설계와는 별개다.
- **`harness/findings-ledger.md` 본문.** 149건·46건·21건은 `diagnosis.md`의 집계를 인용했고
  원장을 직접 세지 않았다.
- **`tests/integration/`·`tests/e2e/`가 무엇을 띄우는지.** 새 테스트가 얹힐 때 전체 실행 시간이
  얼마나 늘지 가늠하지 못했다. 반박 5의 "게이트가 같이 느려진다"에 크기를 못 붙였다.
- **designer 절 여덟 전부.** 아직 안 쓰였다. 「검토한 다른 안」과 「되돌리는 조건」은 이번에도
  반박할 대상이 없었다. 반박 1·2·3·5가 그 절들에서 먼저 답해야 할 것을 적어 뒀다.
