# 29 ponytail과 superpowers context7을 이 레포의 기본 skill(plugin)으로 쓸거야 이것만 활성화하고 나머지는 subagent 등을 커스텀하게 만들 생각이야

> 하네스 v0.6.0 · 1c5da09

## 요청

ponytail과 superpowers context7을 이 레포의 기본 skill(plugin)으로 쓸거야 이것만 활성화하고 나머지는 subagent 등을 커스텀하게 만들 생각이야

## 이 턴의 커밋

```
8aeb2d7 chore(claude): 플러그인을 superpowers·ponytail로 좁히고 context7 추가
```

## 응답

현재 뭐가 켜져 있는지부터 확인한다.

유저 설정엔 전부 `false`인데 세션엔 스킬이 떠 있다 — 다른 곳에서 켜지고 있다. context7은 흔적이 없다(미설치).

Linear은 claude.ai 커넥터라 플러그인과 무관하니 꺼도 안전하다. context7만 설정을 추측하지 않고 확인한다.

context7은 **API 키가 필요하다**(`CONTEXT7_API_KEY` 헤더, 무료 키는 context7.com/dashboard). 키를 커밋에 넣을 수 없으니 환경변수 참조로 쓴다.
