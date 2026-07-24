# APP-178 규약 hook이 통합 브랜치와 원장 커밋을 막는 문제

## 무엇이 문제인가

APP-140의 규약 hook(`.githooks/pre-commit`) 병합 직후 무인 run에서 두 가지가 걸렸다.
둘 다 `--no-verify`로 우회했고, 우회는 규약 게이트를 통째로 비우므로 정식 수정이 필요하다.

| # | 증상 | 원인 | 실측 |
|---|---|---|---|
| ① | 통합 브랜치에서 원장(`harness/findings-ledger.md`) 커밋이 막힘 | skip 목록이 `main`·`dev` 문자열 두 개뿐. `<이름>/dev`(dev worktree를 추적하는 통합 브랜치)는 규약 정규식에 안 맞아 검사에 걸림 | 워크트리에 `LeeSwallow/dev`가 실재하고 dev worktree를 추적한다 |
| ② | 워커가 hook을 켜자 메인 워크트리까지 규약 검사에 걸림 | `git config core.hooksPath .githooks`가 **공용** `.git/config`에 저장돼 모든 worktree가 공유. README가 이 사실을 안 적음 | `git config --show-origin`이 `.git/config`(common dir)를 가리킨다 |

## 무엇을 바꾸나

```mermaid
flowchart TD
    A[커밋 시도] --> B{현재 브랜치}
    B -->|detached HEAD| P[통과: 하네스 worktree]
    B -->|main · dev| P
    B -->|"* /main · * /dev"| P2[통과: 통합 브랜치 계열<br/>APP-178에서 추가]
    B -->|type/app-N/slug| C[check-conventions.sh 규약 검사]
    B -->|규약 밖 이름| C
    style P2 fill:#d6f5d6
```

- `.githooks/pre-commit`의 skip case를 `main | dev | */main | */dev`로 넓힌다. 단 `*/*/*` 빈 arm을 앞에 두어 skip은 한 세그먼트 접두만 덮는다. `LeeSwallow/dev`·`someone/main`을 정확히 덮고, 작업 브랜치(`type/app-N/slug`)와 세그먼트 셋 이상은 계속 검사한다.
- `.githooks/README.md`에 (1) `core.hooksPath`가 worktree 전체에 걸린다는 경고와 "워커(무인 세션)는 이 설정을 켜지 말라", (2) 일회성 검증은 `git -c core.hooksPath=.githooks commit …`으로 그 명령에만 거는 법을 적는다.

②는 코드 변경이 없다. 워커에 hooksPath를 설정하는 코드는 없고(수동 세션 동작), README 문서로만 막는다.

## 결정과 근거

| 결정 | 근거 | 되돌리려면 |
|---|---|---|
| 이슈가 제안한 **upstream 판정(`@{u}`가 origin/dev·origin/main인가)을 채택하지 않는다** | 실측: `git checkout -b fix/app-178/... origin/dev` 하자 git이 `branch.autoSetupMerge` 기본값으로 upstream을 자동 `origin/dev`로 설정했다. 즉 하네스 표준 흐름으로 만든 **모든 작업 브랜치가 origin/dev를 추적**한다. upstream 판정은 규약을 강제해야 할 작업 브랜치 전부를 건너뛴다 — 이슈 "조심할 것"이 경고한 함정 그 자체다 | (해당 없음. 이 판정을 되살리지 않는다) |
| 대신 **이름 글롭 `*/main · */dev`** 로 skip | 실측된 문제 사례(`LeeSwallow/dev`)를 정확히 덮고 작업 브랜치는 남긴다. hook은 "빨리 알려주는 장치"이고 강제는 CI 몫이므로 글롭의 느슨함은 허용 범위 | 글롭을 정밀 정규식으로 교체 |
| skip을 **한 세그먼트 접두로 제한** (`*/*/*` 빈 arm을 skip 앞에 둠) | 리뷰 회차 1 P2. `case`의 `*`는 `/`도 매칭해 `feature/app-1/dev` 같은 규약 밖 3세그먼트 브랜치까지 skip됐다. 통합 브랜치는 `<이름>/dev` 한 세그먼트 접두뿐이다 | `*/*/*` arm 제거 — 단 세그먼트 셋 이상인 통합 브랜치가 실재해야 함 |
| pre-commit skip 로직에 **통합 테스트를 추가**한다 | 지금 이 skip 로직은 테스트가 0이다. 임시 저장소에 `.githooks`+`scripts`를 복사해 `core.hooksPath`를 걸고 실제 커밋을 시도하는 테스트로 ①의 회귀와 과도한 넓힘을 동시에 잡는다 | 테스트가 flaky하면 skip 사유를 기록하고 제거 |

## 범위 밖

- `commit-msg` hook: 원장 커밋 제목(`chore(harness): …`)은 이미 `TITLE_RE`를 통과하므로 손대지 않는다.
- 워커/하네스 코드: hooksPath를 켜는 코드가 없다. README 문서로만 지시한다.
- CI `convention` 잡: 강제는 CI 몫이고 이번 변경과 무관하다.
