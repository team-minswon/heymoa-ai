# 25 descriptiond은 어떻게 작성하지?

> 하네스 v0.5.0 · 0c7e36d

## 요청

descriptiond은 어떻게 작성하지?

## 응답

두 가지로 읽힐 수 있어서 둘 다 답할게.

**규칙 (이 org에서 관찰된 것):** `<역할> - <주요 스택>`. 역할은 명사구, 스택은 `/`로 이어붙인다. 문장도 마침표도 안 쓴다.

```
API Server - Kotlin/Spring
Web - Typescript/Nextjs
AI Service - Python/FastAPI/LangGraph
```

`heymoa-infra`(`AWS / Terraform / Monitoring`)와 `docs`(`PRD / API Spec / Architecture / Flow`)는 역할 파트가 없는데, 서비스가 아니라 관심사 묶음이라 그렇다. 서비스 리포는 앞의 형식을 따른다.

**설정 방법:**
```bash
gh repo edit team-minswon/heymoa-ai --description "AI Service - Python/FastAPI/LangGraph"
```
GitHub UI면 리포 첫 화면 우측 About 옆 톱니바퀴.

리포 설명이 아니라 **PR/이슈 본문 작성법**을 물은 거면 그건 `.github/` 템플릿이 이미 강제하고 있어 — 그쪽이 궁금하면 말해줘.
