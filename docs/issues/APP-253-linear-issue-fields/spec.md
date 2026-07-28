# APP-253 Linear 이슈 담당자·우선순위·라벨 지정

## 무엇이 막혀 있나

`issueCreate`에 `teamId·projectId·title·description` 넷만 싣는다. 그래서 회의 중
"담당자 한지원, 우선순위 높음"이라고 말해도 실제 필드가 아니라 description 텍스트로만
들어간다. APP-249가 그렇게 만들어졌고 Linear에서 열어 보면 Assignee와 Priority가 비어 있다.

이미 만든 이슈를 고칠 도구도 없다. 외부 도구 중 쓰기는 `linear.create_issue`와
`github.create_issue` 둘뿐이고 둘 다 생성만 한다.

권한은 이미 있다 — Linear scope가 `read,write,issues:create`다. **부를 코드만 없다.**

## 스키마 실측

설계 전에 Linear GraphQL 스키마(`linear/linear` `packages/sdk/src/schema.graphql`)를 받아
확인했다. 아래는 전부 실측이다.

| 확인한 것 | 결과 |
|---|---|
| `IssueCreateInput`의 `assigneeId·priority·labelIds·dueDate·stateId·projectId` | 전부 있다 |
| `IssueUpdateInput`도 같은 여섯 | 전부 있다 |
| priority 값 | 스키마 주석 그대로 `0 None, 1 Urgent, 2 High, 3 Medium, 4 Low` |
| `Team`의 `members·states·labels·projects` | 넷 다 있다 |
| 루트 `issueLabels` 쿼리 | 있다 |
| `dueDate` 타입 | `TimelessDate` |
| `issueUpdate(id: String!)`가 UUID를 받나 | **불명확하다.** 주석이 "identifier"라 `APP-253` 형식도 받을 수 있다 |

마지막 항목 때문에 `linear.search_issues`가 UUID를 함께 돌려주게 한다. 확실한 쪽을 쓰면
받는 형식을 추측하지 않아도 된다.

워크스페이스 라벨도 실측했다. 팀 라벨은 `heymoa-ai`·`heymoa-server`·`heymoa-web`이고
`Improvement`·`Bug`·`Feature`는 팀에 안 걸린 전역 라벨이다. `team { labels }`로 짜면
전역 셋을 못 본다. 그래서 라벨만 루트 `issueLabels`에서 가져온다.

## 도구 배치

`linear.list_projects`를 `linear.list_team_options`로 넓힌다. 이미 `team_id` 하나를 받아
팀을 조회하는 도구라 멤버와 상태를 얹을 자리가 거기다. 도구를 새로 만들면 같은 `team_id`로
겹치는 조회를 하는 도구가 둘이 되고, 모델이 둘 다 부르거나 잘못 고른다.

```mermaid
flowchart TB
    subgraph 조회["조회 (read · 승인 없음)"]
        A["`list_teams`<br/>팀 목록"]
        B["`list_team_options`<br/>프로젝트·멤버·상태·라벨"]
        C["`search_issues`<br/>+ UUID + 현재 라벨"]
    end
    subgraph 쓰기["쓰기 (write · 승인 게이트)"]
        D["`create_issue`<br/>+ 담당자·우선순위·라벨·마감일·상태"]
        E["`update_issue`<br/>신규"]
    end
    A --> B --> D
    C --> E
    B -.필요하면.-> E
```

| 도구 | kind | 변경 |
|---|---|---|
| `linear.list_teams` | read | 그대로 |
| `linear.list_team_options` | read | `list_projects` 개명·확장 |
| `linear.search_issues` | read | 반환에 `id`(UUID)와 현재 `labels` 추가 |
| `linear.create_issue` | write | 인자 다섯 추가 |
| `linear.update_issue` | **write** | 신규 |

Linear 도구가 4개에서 5개가 되고 전체는 11개다. APP-102가 정한 MCP 전환선(도구 15개 또는 provider 3개)에 아직
안 닿는다.

계약 이름 하나가 바뀐다(`linear.list_projects` → `linear.list_team_options`). SSE
`tool_call_start`에 나가는 값이지만 heymoa-web은 도구 이름으로 분기하지 않고 문자열을 그대로
렌더한다. mocks와 테스트에만 하드코딩돼 있고 `list_projects`는 거기에도 없다.

`update_issue`를 `kind="write"`로 등록하면 `WRITE_TOOLS`가 `kind`에서 파생되므로 APP-79
승인 게이트가 자동으로 걸린다. **게이트 코드는 안 건드린다.**

## 흐름

```mermaid
sequenceDiagram
    participant M as 모델
    participant T as 도구
    participant U as 사용자
    participant L as Linear

    Note over M,L: 기존 이슈에 담당자를 붙인다
    M->>T: search_issues("루프백")
    T->>L: issueSearch
    L-->>T: id(UUID) · identifier · 현재 라벨
    M->>T: list_team_options(team_id)
    T->>L: team{projects,members,states} + issueLabels
    L-->>T: 사람·라벨·상태 한 번에
    M->>T: update_issue(id, assignee_id, label_ids=전체)
    T-->>U: 승인 요청 (write)
    U-->>T: 승인
    T->>L: issueUpdate
```

라벨은 모델이 합친다. `labelIds`가 교체 시맨틱이라 새 라벨만 보내면 기존 라벨이 지워진다.
`search_issues`가 현재 라벨을 돌려주고, docstring이 "전체 목록을 보낸다, 빠뜨리면 지워진다"를
명시한다. 도구가 대신 합쳐 주지 않는다 — 그렇게 하면 채팅으로 라벨을 뗄 수 없어진다.

## 오류 처리

새로 만들 게 없다. `_post`가 401·403을 `tool_error`로 돌리고 `_linear_data`가 GraphQL
`errors`를 `tool_error`로 돌린다. `update_issue`도 같은 헬퍼를 탄다.

새 경로는 하나다. `issueUpdate`가 `errors` 없이 빈 결과를 주면
`tool_error("이슈를 수정하지 못했습니다")`로 돌린다. `create_issue`가 이미 같은 모양이다.

UUID 노출은 이미 막혀 있다. APP-247이 `_finished`에 정규식 마스킹을 넣어서
`list_team_options`가 사람 이름과 UUID를 같이 돌려줘도 SSE `tool_call_result`에는 안 나간다.
`ToolMessage` 내용은 그대로라 모델은 UUID를 계속 받는다.

빈 문자열은 `None`으로 바꿔 보낸다. `project_id`에서 이미 밟은 함정이다 — 빈 문자열을 그대로
보내면 Linear가 없는 대상으로 읽고 거절한다.

## 테스트

| 무엇을 지키나 | 어디 |
|---|---|
| `linear_update_issue`가 `WRITE_TOOLS`에 들어간다 | unit — `test_chat_tools.py`의 기존 단정 수정 |
| `contract_name`이 `linear.update_issue`로 되돌린다 | unit |
| `create_issue`가 지정 필드를 GraphQL variables에 싣는다 | unit — 대역 transport로 payload 검사 |
| 빈 값이 `null`로 나간다 (빈 문자열이 아니다) | unit |
| `update_issue`가 승인 없이는 외부 호출 0회 | integration — `test_tool_approval.py` 패턴 |
| `list_team_options`가 전역 라벨을 포함한다 | unit — 루트 `issueLabels` 응답 대역 |

## 일부러 안 하는 것

| 안 한 것 | 왜 |
|---|---|
| 도구가 라벨을 자동으로 합치기 | 왕복이 늘고 채팅으로 라벨을 뗄 수 없어진다. 모델과 docstring에 맡긴다 |
| `estimate`·`parentId`·`cycle` | 요청이 없다. 필요해지면 뮤테이션에 필드 한 줄씩이다 |
| GitHub 쪽 같은 확장 | 이 이슈는 Linear만 본다 |
| MCP 어댑터 전환 | 전환선(도구 15개·provider 3개)에 안 닿았고, MCP는 `kind`를 안 줘서 승인 게이트가 이름 문자열 매칭으로 퇴화한다 |

## 되돌리는 조건

| 결정 | 뒤집을 때 |
|---|---|
| `list_projects`를 개명해 흡수 | 조회 항목이 늘어 한 응답이 모델 컨텍스트를 압박하면 다시 쪼갠다 |
| 라벨 합침을 모델에 맡김 | 라벨이 실제로 지워지는 사고가 나면 도구가 합치도록 바꾼다 |
| 라벨만 루트 `issueLabels` | 워크스페이스가 커져 다른 팀 라벨이 섞여 보이면 필터를 건다 |
