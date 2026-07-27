# APP-247 대상 조회 도구 — 팀·프로젝트·레포를 사용자에게 묻지 않기

## 무엇이 막혀 있나

챗봇에 "이거 이슈로 만들어줘"를 부탁하면 이렇게 답한다.

> 리니어 이슈 생성에 필요한 팀 ID가 워크스페이스에 없어 바로 발행은 못 합니다.
> Linear 팀 ID를 알려주시면 즉시 생성해 드리겠습니다.

`linear_create_issue`가 `team_id`를 받는데 **그 값을 알아낼 도구가 없다.** 외부 도구 3개가
전부 실행형이고 `linear.search_issues`는 이슈 제목 검색이라 대상 정보를 주지 않는다.
Linear GraphQL의 `issueCreate`는 `teamId`(UUID)를 필수로 요구하고, 사용자는 그 값을 모른다.

GitHub은 증상이 약할 뿐 원인이 같다. `owner/name`은 사람이 아는 문자열이라 답할 수는 있지만
매번 타이핑해야 한다.

프로젝트는 세 번째 얼굴이다. `issueCreate`에 `projectId`를 안 실어서 생성된 이슈가 팀
백로그에 프로젝트 없이 떨어진다. optional이라 에러는 안 나고 조용히 빈다.

권한은 이미 있다 — Linear `read,write,issues:create`, GitHub `repo`. **부를 코드만 없다.**

## 조회 도구 3개

전부 `kind="read"`다. 승인 게이트에 안 걸리고 자동 실행되며, `credential` 필터가 미연동
provider에서 알아서 숨긴다. 반환은 사람이 읽는 문자열로 기존 도구와 같다.

결과는 `ToolMessage`로 checkpoint에 영속화되므로 **개수 상한을 둔다.** `notes_read`가
`MAX_TRANSCRIPT_CHARS`로 막는 것과 같은 이유다.

| 도구 | 인자 | 호출 |
|---|---|---|
| `linear.list_teams` | 없음 | `{ teams { nodes { id key name } } }` |
| `linear.list_projects` | `team_id` | `{ team(id:) { projects { nodes { id name state } } } }` |
| `github.list_repos` | `query`(선택) | `GET /user/repos?sort=updated&per_page=100` |

### GitHub은 왜 검색인가

`repo` scope라 `/user/repos`가 개인 레포까지 전부 준다. Linear 팀·프로젝트는 개수가 적어
전체 목록이 맞지만 레포는 수가 많고, 사용자는 대개 이름을 안다. `query`가 있으면 이름으로
거르고 없으면 최근 수정 순 상위 20개를 준다. 검색 결과도 20개에서 자른다.

**100개 fetch가 상한이다.** 그보다 뒤에 있는 레포는 검색어로도 안 잡힌다. 되돌리는 조건:
레포가 많은 조직에서 못 찾는다는 제보가 오면 GitHub search API로 올린다.

### `_get` 헬퍼가 새로 필요하다

`external.py`에는 `_post`밖에 없다. Linear는 GraphQL이라 전부 POST고 GitHub 이슈 생성도
POST여서 GET을 쓸 일이 없었다. `github.list_repos`는 GET이라 헬퍼를 하나 더 만든다 —
예외 처리와 401·403 규약은 `_post`와 같다.

## 프로젝트는 팀과 같은 규칙

프로젝트가 하나면 자동으로 붙이고, 여럿이면 **이름으로** 묻는다. 팀과 동일하다.

`linear_create_issue`에 `project_id`를 선택 인자로 더하고 mutation에 변수를 하나 늘린다.

```
mutation Create($teamId: String!, $title: String!, $description: String)
              → ($teamId: String!, $projectId: String, $title: String!, $description: String)
```

비어 있으면 `null`로 보낸다. `projectId`가 optional이라 **안 넘기면 지금과 완전히 같다** —
기존 호출 경로가 안 깨진다.

## 순서는 docstring이 유도한다

코드가 순서를 강제하지 않는다. 모델이 도구를 보고 스스로 부른다. 그래서 안내를 어디 두느냐가
갈린다.

**docstring에만 둔다.** 이 레포가 이미 그 방식으로 도구 간 순서를 유도하고 있고
(`notes_read`의 "`note_id`는 `notes_list`나 `transcripts_search` 결과에서 고릅니다")
실제로 동작한다. 코드와 지시가 같은 커밋에 있어 추적도 된다.

profile instruction은 APP-130에서 Langfuse로 이관돼 저장소 밖에 있다. 거기에 넣으면 더 강한
지시가 되지만 PR에 안 담기고 롤백 경로가 다르다. 되돌리는 조건: docstring만으로 모델이 순서를
못 밟으면 그때 Langfuse 프롬프트에 한 줄을 더한다. 지금 둘 다 하면 효과를 분리해서 볼 수 없다.

## 배선할 것이 없다

`registry.py`의 `TOOLS`에 `ToolSpec` 세 줄이 전부다. `WRITE_TOOLS`·`CONTRACT_NAMES`는
`TOOLS`에서 파생되고, 점→밑줄 변환은 `ToolSpec.model_name`이, 미연동 필터는 `tools_for()`가
이미 한다.

| 경계 | 영향 |
|---|---|
| 레이어 | 전부 `infrastructure/chat/tools` 안. 의존 방향 안 건드림 |
| 계약 | SSE 이벤트의 도구 이름이 자유 문자열이라 변경 없음 |
| heymoa-server · heymoa-web | 무변경. 도구 이름을 하드코딩한 곳이 없음 |
| 권한 | 기존 scope로 충분. 재연동 불필요 |

## 검증

**단위** — 레지스트리와 바인딩 규칙만 본다(`tests/unit/test_chat_tools.py`). 새 도구의
`@tool` 이름과 `ToolSpec.name`이 짝을 이루는지, 미연동 provider에서 안 보이는지는 기존
테스트가 `TOOLS`를 훑어서 자동으로 잡는다.

**통합** — 도구 동작은 여기서 본다(`tests/integration/test_tool_approval.py`). 이 레포가
외부 도구를 이미 그렇게 검증하고 있고, 도구가 `runtime`을 그래프에서 주입받아야 실행되기
때문이다. 가짜 모델이 `list_teams` → `create_issue(team_id=조회한 값, project_id=…)` 순으로
부르고, 쓰기 도구라 **승인 interrupt가 여전히 걸리는지**까지 본다. 조회 도구가 승인 없이
지나가는 것, 검색어가 레포 목록을 좁히는 것, `_get`의 401이 스트림을 안 끊는 것도 같은
파일에서 확인한다.

**수동** — 실제 Linear 연동으로 한 번 끝까지 돌려보고 결과를 이슈 댓글에 남긴다. 이 설계의
가정("모델이 순서를 밟는다")은 진짜 모델로만 검증된다.

## 일부러 안 하는 것

- **eval 케이스.** 모델이 실제로 조회를 먼저 하는지는 `tests/eval/`이 볼 자리다. 넣으면
  "도구가 없다"는 명확한 문제를 고치는 작업에 모델 품질 검증이 얹혀 범위가 흐려진다.
  되돌리는 조건: 수동 확인에서 순서를 못 밟으면 그때 케이스를 넣는다
- **라벨·담당자·우선순위 등 나머지 생성 필드.** 지금도 안 실리고 있다. 대상(팀·프로젝트·레포)과
  성격이 달라 한 이슈에 묶을 이유가 없다
- **연동 시 기본 대상 저장.** 별도 이슈다. 팀이 여럿일 때 되묻는 것마저 없애는 UX 개선이고
  server·web·계약이 함께 바뀐다. Slack이 붙기 전에 세 provider를 한 구조로 잡는 것이 맞다
- **GitHub App 전환.** 보류. 트리거는 외부 팀에 연동을 요청해야 할 때다

## 성공 기준

- [ ] team ID 없이 "이슈 만들어줘" → 승인 카드 → 생성까지 완주
- [ ] 대상이 하나면 안 묻고, 여럿이면 이름으로 묻는다. UUID를 사용자에게 노출하지 않는다
- [ ] 생성된 Linear 이슈가 지정한 프로젝트에 붙는다
- [ ] GitHub도 레포명을 되묻지 않고 목록에서 고른다
- [ ] 미연동 provider의 도구는 모델에게 안 보인다
- [ ] 401·403은 예외를 올리지 않고 `tool_error`로 돌려준다
- [ ] `ruff` · `mypy` · `lint-imports` · `pytest` 네 검사 통과
