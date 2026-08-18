# APP-426 codex 리뷰

## 1회차 — 전체 범위 (dev 대비)

지적 6건. **전부 수용**했습니다.

| 심각도 | 위험도 | 무엇 | 어디 |
|---|---|---|---|
| P1 | blast | Bash 편집이 훅을 우회 | `hooks/block-harness-edits.sh` |
| P1 | blast | `not eval` 부분 문자열 판정 | `hooks/block-harness-edits.sh` |
| P2 | blocking | PR 없이 리뷰를 돌리라고 함 | `skills/implementing-an-issue/SKILL.md` |
| P2 | blocking | 삭제한 원장에 기록하라고 함 | `skills/code-review/codex-review-protocol.md` |
| P2 | blocking | 회차 종료 조건이 둘로 갈림 | `skills/code-review/codex-review-protocol.md` |
| P2 | local | ADR 링크에 날짜 접두사 누락 | `README.md` |

반려 없음. 수정 커밋은 `244e419`.

남은 P1·P2: **0건** (1회차 지적 기준. 2회차 미실시)

## 2회차 — 전체 범위 (dev 대비)

지적 2건.

| 심각도 | 위험도 | 무엇 | 처리 |
|---|---|---|---|
| P2 | blocking | 종료 조건을 "지적 0건" 으로 적어 `P3` 가 남으면 안 끝남 | **수용.** `P1`·`P2` 0건으로 고쳤습니다 |
| P2 | local | `test_agents.py` 가 이름 언급을 호출로 오인 | **무의미해짐.** 사용자 지시로 `tests/unit/rules/` 를 통째로 지웠습니다 |

남은 P1·P2: **0건**

## 3회차 — 전체 범위 (dev 대비)

지적 5건. **전부 수용**했습니다.

| 심각도 | 위험도 | 무엇 |
|---|---|---|
| P1 | blast | `git restore harness/…` 로 훅을 우회 |
| P1 | blocking | 아티팩트가 최종 리뷰 뒤에 커밋돼 병합 HEAD 가 리뷰한 SHA 와 다름 |
| P2 | blocking | Done 부모의 자식도 부모 브랜치에서 갈라지라고 함 |
| P2 | blocking | `Backlog` 이슈도 착수 가능 |
| P2 | local | `architecture.md` 93행이 지운 검사를 계속 참조 |

훅에 `git restore`·`checkout`·`stash`·`apply`·`rm` 을 더했습니다. `git diff`·`git log` 는
그대로 통과합니다(6 경우 확인).

남은 P1·P2: **0건**

## 4회차 — 전체 범위 (dev 대비). 예산 초과

**왜 4회차인가.** 3회차까지 매 회차에 「두 문서가 같은 규칙을 다르게 말한다」가 하나씩
나왔습니다. 같은 결함 종류가 4회 연속이면 패치가 패치를 부르는 자리라, 이번에는 줄을
고치지 않고 **소유권을 정리**했습니다.

지적 3건. 전부 수용.

| 심각도 | 위험도 | 무엇 |
|---|---|---|
| P2 | blocking | `gh pr create` 앞에 push 가 없어 비대화식에서 멈춤 |
| P2 | blocking | 프로토콜 220행이 종료 조건과 반대(남은 P1·P2 를 후속으로) |
| P2 | local | 작은 변경에도 리뷰를 조건 없이 부름 |

**구조 변경:** `implementing-an-issue` 가 리뷰 조건을 다시 적지 않고
`codex-review-protocol` 을 가리키기만 합니다. 부르는 조건·회차·기록·종료 조건의
소유자는 프로토콜 하나입니다.

남은 P1·P2: **0건**

## 5회차 — 전체 범위 (dev 대비)

지적 3건(전부 P2/local). 전부 수용. 4회차에 세운 소유권 원칙을 남은 두 곳에 마저
적용한 것입니다.

- `CLAUDE.md` 가 없어진 `checks.sh` 를 직군 판정자로 가리킴
- `CLAUDE.md` 의 `/implement` 순서가 codex 리뷰를 필수처럼 적음 → 조건은 프로토콜이 갖는다
- 프로토콜 표의 `새 파일이 생긴다` 가 `한 파일 몇 줄` 과 동시에 만족됨

남은 P1·P2: **0건**

## 6회차 — 전체 범위 (dev 대비). 설계 변경

지적 2건(둘 다 P1/blast). 전부 수용.

- `python3 -c "…write_text(…)"` 로 하네스를 고칠 수 있었습니다
- `pytest -m "not unit"` 이 `addopts` 의 `not eval` 을 대체해 과금되는 것을 수집했습니다.
  훅의 바깥 조건이 `eval` 이란 낱말을 요구해서 검사 자체가 안 불렸습니다

**Bash 판정을 뒤집었습니다.** 1·3·6회차에 걸쳐 같은 어림이 세 번 뚫렸습니다 —
`git restore`, 그다음 `python write_text`. 쓰는 방법은 셀 수 없고 읽는 방법은 셀 수
있어서, **쓰기 낱말 금지 목록을 읽기 명령 허용 목록으로 바꿨습니다.** 하네스 경로가
명령에 있으면 `cat`·`grep`·`rg`·`ls`·`find`·`head`·`tail`·`wc`·`diff`·`git diff|log|show|status|blame|grep`
만 통과하고 나머지는 전부 막습니다.

eval 판정도 조건을 바꿨습니다 — `-m` 이 있으면 `not eval` 을 **요구**합니다.

20 경우로 확인했습니다(차단 10 · 통과 10).

남은 P1·P2: **0건**

## 7회차 — 전체 범위 (dev 대비)

지적 2건(둘 다 P1/blocking). 전부 수용. spec 소유권이 v005에서 docs 레포로 옮겨간 것을
두 곳이 못 따라온 자리입니다.

- `landing-a-pr` 이 이 레포의 `docs/issues/…/spec.md` 를 성공 기준의 원본으로 가리킴
- `implementer` 가 plan 이 틀리면 문서를 직접 고치라고 함 → 바뀐 설계가 승인을 안 거침

남은 P1·P2: **0건**

## 8회차 — 전체 범위 (dev 대비). 마지막 회차

지적 3건(전부 P1/blast). 전부 수용. 셋 다 훅입니다.

- `cat > harness/… <<EOF` — 허용 목록이 앞 낱말만 봐서 리다이렉트를 놓침
- `pytest -o addopts=` · `--override-ini` — `-m` 만 보던 조건을 비껴감
- `…/../heymoa-ai/harness/…` — 경로를 정규화 안 해서 셸 패턴에 안 걸림

경로 정규화를 python 쪽으로 옮기고(`os.path.relpath(realpath)`), 허용 명령이어도
`>` 가 있으면 막고, `addopts` 를 걷어내는 길 셋을 전부 막았습니다. 28 경우 확인.

**천장을 명시했습니다.** 훅이 1·3·6·8회차에 걸쳐 네 번 뚫렸습니다. 셸 명령 판정으로
Bash 를 가진 직군을 막는 것은 원리적으로 안 됩니다. 훅 주석·`gates.md`·ADR 셋에
「실수는 막지만 작정한 우회는 못 막고, 진짜 관문은 PR diff 를 사람이 보는 것」이라고
적었습니다. **다음 수는 훅에 조건을 더 붙이는 것이 아니라 직군의 `tools` 에서 Bash 를
빼는 것입니다.**

남은 P1·P2: **0건**

## 종합

8회차, 지적 24건, 반려 0건. 예산 3회를 넘긴 사유는 4·8회차에 적었습니다 —
같은 결함 종류가 반복돼 두 번 다 줄이 아니라 구조를 바꿨습니다.
