# 마커 없이 도는 tests/harness_loop — 설계 반박

## 무엇을 봤나

설계 단계 앞이라 spec에 「설계」·「성공 기준」·「되돌리는 조건」이 아직 비어 있다.
그래서 채워진 절, 즉 「지금 어떻게 생겼나」와 「확인 못 한 것」만 공격했다.

읽은 각도는 넷이다.

| 각도 | 어떻게 |
|---|---|
| 적힌 것이 실제 코드와 맞나 | `61a6548^`에서 지워진 4개 파일을 꺼내 두 자리에 놓고 `pytest`·`mypy`·`ruff`를 실제로 돌렸다 |
| 대상이 맞나 | `docs/issues/APP-323-harness-v004-skeleton/diagnosis.md`와 `harness/v004-2026-08-01/README.md`를 대조했다 |
| 이미 뒤집힌 방향인가 | `docs/decisions/`의 10장 중 `2026-07-22-strip-premature-harness.md`를 읽었다 |
| 위험이라 적힌 것이 진짜 위험인가 | spec의 「되살리면 바로 어긋나는 것」 7개를 하나씩 재현했다 |

## 반박

### 1. 버리기로 진단된 1,001줄에 674줄을 덧댄다

- **갈래**: 코끼리
- **심각도**: 치명
- **무엇이 깨지나**: 이 이슈가 테스트를 붙일 대상과, v004 진단이 버리기로 적어둔 대상이 같은
  코드다. 붙이고 나면 둘 중 하나가 된다. v004가 build 워크플로를 세우는 순간 674줄이 같이
  지워지거나, 반대로 "테스트가 674줄 붙어 있어서 못 지운다"가 되어 폐기를 막는다. 뒤쪽이 더
  비싸다. 이 이슈가 v004 전환의 문턱을 스스로 올린다.
- **근거**: `docs/issues/APP-323-harness-v004-skeleton/diagnosis.md` 270행이 **"`scripts/harness_loop/`
  1,001줄은 버린다"**고 적는다. 근거로 원장 149건 중 46건이 이 코드에서 나왔고 그중 21건이 붙은
  `land.py`가 한 번도 안 돌았다는 것을 든다. `CLAUDE.md`도 이 모듈을 "v003 무인 루프. v004가
  대체하는 중"으로 적고, `harness/current`는 이미 `v004-2026-08-01`을 가리킨다.
  반대쪽 근거도 같은 무게로 있다. `harness/v004-2026-08-01/README.md`의 되돌리는 조건은
  **"`harness/current`를 v003으로 돌리면 끝이다. v003은 손대지 않았다"**이고, 같은 문서의
  「아직 안 된 것」 첫 줄이 "워크플로가 `checks` 하나뿐이다"다(지금은 `pick`·`design`·`review`가
  더 있고 `build`는 여전히 없다 — `harness/v004-2026-08-01/workflows/` 실물이 넷이다).
  **버릴 것이라는 문서와 되돌릴 곳이라는 문서가 서로 반대를 말하고, 어느 쪽도 APP-327을 언급하지
  않는다.** spec의 「확인 못 한 것」 2번이 이것을 그대로 미해결로 넘긴다.
- **어떻게 피하나**: 설계가 무엇을 고를지는 `planner`의 몫이지만, 두 문서 중 어느 쪽이 이기는지를
  정하지 않고는 배치도 범위도 성공 기준도 못 정한다. 이 결정이 첫 항목이어야 한다.

### 2. 지워진 37개는 지금 이 코드에서 전부 초록이다

- **갈래**: 호랑이
- **심각도**: 치명
- **무엇이 깨지나**: 이슈의 전제는 "지금 이 코드는 고쳐도 아무도 안 잡는다"인데, 되살리기는 지금
  상태가 초록이라는 것을 확인만 한다. 회귀를 한 건도 안 잡는다. 성공 기준이 "37개가 초록"으로
  적히면, 그 기준은 코드를 한 줄도 안 고친 지금 이미 충족된다. 판정할 수 없는 기준이다.
- **근거**: `61a6548^`에서 4개 파일을 꺼내 그대로 두 자리에서 돌렸다.
  마커 밖(`.harness/runs/` 임시 폴더)에서 `37 passed`, `tests/unit/` 밑에서도 `37 passed`였다.
  같은 상태에서 `uv run mypy`가 `Success: no issues found in 302 source files`,
  `uv run ruff check`가 `All checks passed!`였다. 즉 이 이슈의 작업량은 파일 4개를 꺼내
  옮기는 것이고 검사 넷이 그대로 통과한다.
  그리고 원장 21건이 붙은 자리는 되살린 뒤에도 0줄이다. 지워진 `test_land.py`의 6개가 부르는
  것은 `pr_touches_harness`·`identifier_from_branch`·`build_done_comment`·`review_clean`·
  `_round_bodies` 다섯 개 순수 함수뿐이고, squash merge와 Done 전이와 원장 커밋을 실제로 하는
  `land()`(`scripts/harness_loop/land.py` 200~318행)·`_commit_ledger`·`open_dev_prs`는 한 번도
  안 불린다. **되돌릴 수 없는 일을 하는 함수가 정확히 커버 밖에 남는다.**
- **어떻게 피하나**: 성공 기준을 "37개 초록"이 아니라 "무슨 명령이 무엇을 잡느냐"로 쓴다.
  잡는 것이 없으면 이 이슈는 커버리지 숫자만 옮긴다.

### 3. 공허 통과는 한 건짜리 버그가 아니라 이 테스트 묶음의 성질이다

- **갈래**: 호랑이
- **심각도**: 높음
- **무엇이 깨지나**: spec은 공허 통과를 "지워진 테스트 중 하나"로 적었다. 한 건을 고치면 되는
  문제처럼 읽히지만, 같은 판정 방식이 37개 전부에 깔려 있다. 살아 있는 결함 하나가 37개를
  그대로 지나간다. `scripts/harness_loop/worker.py` 25행의 `_PROMPT`가 고르라고 나열하는
  `planner`가 `.claude/agents/`에 없다(있는 것은 approver·challenger·designer·docs-engineer·
  implementer·qa-engineer·reviewer·surveyor와 v003 넷이다). 46행은 "plan.md가 있으면 `planner`를
  부르지 말고"까지 적는다. 지워진 `test_worker.py`는 프롬프트 문자열을 7개나 단언하면서
  (`working-an-issue`·`autonomous-run`·`origin/dev`·`merge는 하지`·원장 절대 경로·헬퍼 CLI 경로)
  로스터는 안 본다. 그대로 되살리면 초록인 채로 이 결함이 남는다.
- **근거**: 공허 통과 자체는 재현했다. `test_worker.py` 62행의 `_boom(repo_root, identifier)`은
  인자 2개인데 `run_issue`는 220행에서 `add_worktree(repo_root, issue.identifier, branch)`로 3개를
  넘긴다. `TypeError`가 나고 221행의 `except Exception`이 잡아 detail이 `"worktree 생성 실패: …"`로
  시작하므로 69행 단언이 맞는다. 63행이 심어둔 `RuntimeError` 문구는 결과에 한 번도 안 나타난다.
  `.claude/agents/`에 `planner`가 없는 것은 디렉터리를 나열해 확인했다.
- **어떻게 피하나**: "무엇이 초록인가"가 아니라 "지금 살아 있는 결함 중 무엇이 빨개지나"로
  판정을 뒤집는다. 최소한 위 두 건은 되살리기 직후 빨개져야 한다.

### 4. `planner`는 ADR이 이미 걷어낸 역할이다

- **갈래**: 호랑이
- **심각도**: 보통
- **무엇이 깨지나**: `_PROMPT`의 문자열을 단언으로 고정하는 방식을 되살리면, 이 레포가 한 번
  뒤집은 방향이 테스트로 굳는다. 다음 사람이 프롬프트를 v004에 맞추려 할 때 테스트가 먼저
  빨개지고, 그러면 프롬프트가 아니라 테스트를 고치게 된다.
- **근거**: `docs/decisions/2026-07-22-strip-premature-harness.md`(frontmatter `status: active`)의
  표 넷째 줄이 "agent 3종 (planner·implementer·verifier)"를 걷어낸 것으로 적고, 이유는
  "superpowers의 SDD가 주는 역할과 겹쳤다. 겹치면 어느 쪽이 이기는지 알 수 없다"이다.
  되돌리는 조건도 그 문서에 적혀 있고 아직 충족됐다는 기록이 없다. 그런데
  `scripts/harness_loop/worker.py` 25·46행이 아직 `planner`를 부르고,
  `harness/v004-2026-08-01/agents/challenger/AGENT.md` 11·64행도 `planner`에게 넘기라고 적는다.
  **이 반박 문서를 쓰게 한 지시문 자체가 없는 직군을 가리킨다.**
- **어떻게 피하나**: 프롬프트 문자열 단언의 범위를 정한다. 문자열이 있는지가 아니라 그 문자열이
  가리키는 것(직군 파일·skill 심링크·경로)이 실재하는지를 보면 이 결함이 잡힌다.

### 5. `tests/harness_loop/`로 되살리면 두 곳이 동시에 걸린다

- **갈래**: 호랑이
- **심각도**: 보통
- **무엇이 깨지나**: 원래 경로로 되살리는 선택지가 사실상 막혀 있다. 규칙 테스트가 깨지는 것에
  더해, 이 이슈의 PR이 자기 자신을 무인 merge 대상에서 떨어뜨린다.
- **근거**: `tests/harness_loop/`에 `test_land.py` 하나만 두고 돌려봤더니
  `tests/unit/rules/test_markers.py::test_모든_계층_폴더에_마커가_있다`가
  `Extra items in the left set: 'harness_loop'`로 실패한다(1 failed, 7 passed).
  그리고 `scripts/harness_loop/land.py` 30행의 `_HARNESS_PREFIXES`에 `tests/harness_loop/`가
  들어 있고, 257~268행이 `pr_touches_harness(files) and not unattended`일 때 자동 발견 경로에서
  그 PR을 건너뛴다. 무인 루프가 자기 테스트를 붙이는 PR 앞에서 사람을 부른다.
  `tests/unit/` 밑으로 두면 둘 다 안 걸린다(같은 37개가 그 자리에서 통과했고 `tests/unit/rules/`
  753개도 함께 초록이었다).
- **어떻게 피하나**: 배치를 정할 때 이 두 가지를 같이 판정한다. `_HARNESS_PREFIXES`에 남은
  `tests/harness_loop/` 문자열을 어떻게 할지도 같은 결정에 딸린다.

### 6. spec이 위험으로 적은 둘은 안 문다

- **갈래**: 종이호랑이
- **심각도**: 낮음
- **무엇이 깨지나**: 없다. 다만 설계가 이 둘을 위험으로 다루면 없는 일에 시간을 쓴다.
- **근거**: 첫째, "`unit` 아래에 두면 `.env`가 정의한 이름이 전부 지워진다". `tests/conftest.py`
  76행의 삭제 로직은 실재하지만, 지워진 4개 파일을 `tests/unit/` 밑에 그대로 넣고 돌려도
  `37 passed`였다. 둘째, "`61a6548`이 `land.py`를 44줄 고쳤으니 `test_land.py`가 낡았다"는 걱정.
  `git show 61a6548 -- scripts/harness_loop/land.py`는 순수 추가다(`squash_subject`·`squash_body`
  신설과 merge 호출에 인자 추가). 기존 함수 시그니처는 안 건드렸고, 새 함수 둘은
  `tests/unit/rules/test_squash_naming.py` 8개가 이미 덮는다.
- **어떻게 피하나**: 이 둘을 「되살리면 바로 어긋나는 것」에서 뺀다.

## 안 본 것

- **Linear 이슈 본문을 못 읽었다.** 이 세션에도 Linear 도구가 없다. surveyor가 「확인 못 한 것」
  1번으로 남긴 것이 그대로 남았고, **이 반박도 이슈가 실제로 무엇을 요구하는지 모르는 채로 썼다.**
  "되살린다"가 아니라 "다시 쓴다"이거나 본문이 배치를 지정했다면 5번은 통째로 빗나간다.
  설계 단계가 본문을 못 읽는다면 그 사실 자체가 다음 게이트에서 판정돼야 한다.
- **PR #80 본문과 리뷰를 안 읽었다.** APP-298이 왜 37개를 지웠는지는 여전히 모른다.
  마커 규칙과 같은 커밋이라는 것까지가 사실이다.
- **원장 46건·21건의 내용을 안 읽었다.** `harness/findings-ledger.md`가 150행이라는 것과
  진단 문서가 그 숫자를 댄다는 것만 확인했다. 어떤 결함이 어떤 테스트로 잡혔을지는 안 봤다.
- **`work`·`land`를 실제로 안 돌렸다.** 키가 없다. `land()`의 분기는 코드를 읽어 짚었다.
- **v004의 `build` 워크플로 계획을 모른다.** 폴더에 없다는 것만 확인했고, 언제 서는지·
  `scripts/harness_loop/`를 대체하는 순서가 어떻게 되는지는 적힌 곳을 못 찾았다. 1번의
  경중이 여기에 걸려 있다.
