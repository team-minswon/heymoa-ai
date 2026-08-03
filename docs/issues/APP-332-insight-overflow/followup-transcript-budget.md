# 후속 이슈 초안 — 채팅 컨텍스트의 전사 블록 예산

APP-332 설계 중에 나온 것이다. 무인 세션이라 Linear MCP 도구가 없어 이슈를 못 팠다.
**사람이 이 본문 그대로 이슈를 판다** (team `App`, label `heymoa-ai`, status Todo,
relation: related to APP-332 — 막지는 않는다). 파기 전에 "전사"·"컨텍스트 예산"·
"whole_note"·"토큰"으로 중복을 한 번 훑는다.

제목: 채팅 컨텍스트의 전사 블록 예산

---

채팅 컨텍스트에서 크기를 실제로 지배하는 것은 전사인데 이 경로에는 상한이 하나도
없습니다. `whole_note` 리트리버가 `notes.note()` 결과를 그대로 매 턴 SystemMessage
블록으로 씁니다. `clamp()`를 부르는 자리는 도구 결과 전용(`agent/tool_output.py`)이라
이 경로를 지나지 않습니다.

`profiles.yml`의 주석은 "이력만의 예산. 전사 블록은 `context:`가 정한다"고 적어
두었는데, `context: whole_note`는 아무 예산도 정하지 않습니다. 문서가 없는 예산을
있다고 말하고 있습니다.

## 할 일
- [ ] `whole_note` 블록에 상한을 겁니다 (`clamp()` 재사용 여부부터 판단)
- [ ] 잘린 뒤쪽을 모델이 되찾는 경로를 두 프로필 모두에 만듭니다. `note` 프로필에
      `tools:`가 없는 것과 `meeting` 프로필의 `exclude_note_id`를 같이 봅니다
- [ ] 한 턴 예산의 주인을 한곳으로 모으고, 넘칠 때 누구를 깎는지를 적습니다
- [ ] `profiles.yml` 주석을 실제 동작과 맞춥니다

## 조심할 것
그냥 자르면 안 됩니다. `note` 프로필에는 `tools:`가 없어서 잘린 뒤쪽을 되찾을 방법이
아예 없고, `meeting` 프로필은 현재 노트를 전사 검색에서 뺍니다(`exclude_note_id`).
전사를 자르는 것과 되찾는 길을 같이 설계해야 합니다.

한 턴 예산의 주인이 넷으로 흩어져 있습니다. `profiles.yml`의 `limits.history`,
`tools/notes.py`의 `MAX_NOTE_CHARS`, `agent/context/history.py`의 `MAX_HISTORY_CHARS`,
그리고 APP-332가 더할 `MAX_SUMMARY_CHARS`입니다. 예산이 넘칠 때 무엇을 먼저 깎는지가
아무 데도 안 적혀 있습니다.

APP-332는 요약 덩어리에만 상한을 겁니다. 전사를 일부러 범위 밖으로 둔 근거는
`docs/issues/APP-332-insight-overflow/spec.md`의 「하려는 것과 하지 않는 것」과
같은 폴더 `challenge.md`의 반박 1·7에 있습니다.

## 성공 기준
- [ ] `whole_note` 블록의 크기가 상한 아래임을 단언하는 테스트가 있습니다
- [ ] 잘린 뒤쪽을 모델이 되찾을 수 있는 경로가 `note`·`meeting` 두 프로필 모두에 있습니다
- [ ] 예산이 넘칠 때 무엇부터 깎는지가 한 문서에 적혀 있습니다
