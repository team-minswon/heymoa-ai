# 프로젝트 개념 요약의 틀린 인용만 버리기

운영 로그(9/28~10/1)에 `CONCEPT_SUMMARY` 가 `ValueError: 승인항목 revision이 모델 입력과 다릅니다`
로 3건 실패했다. 모델이 인용 하나를 입력에 없는 revision 으로 적으면 `resolve_approved` 가 올리고,
요약 전체가 `INVALID_OUTPUT` 이 된다.

## 바꾸는 것

```mermaid
flowchart LR
    A[모델 출력 문장] --> B{인용 하나씩 되돌리기<br/>`to_summary_reading`}
    B -->|입력과 맞음| C[출처로 남김]
    B -->|번호·revision·근거가 입력에 없음| D[그 인용만 버리고 사유를 셈]
    C --> E{문장에 출처가 남았나}
    D --> E
    E -->|예| F[문장 유지]
    E -->|아니오| G[문장 버림]
    F --> H{남은 문장이 있나}
    G --> H
    H -->|없고 버린 인용이 있음| I[첫 사유로 지금처럼 실패]
    H -->|있음| J[성공 + 버린 수를 지표·로그로]
```

| 단계 | 자리 | 내용 |
|---|---|---|
| 1 | `application/services/project_references.py` | 인용 하나를 출처로 되돌리는 `resolve_approved_citation`·`resolve_description_citation`. 번호·revision·근거가 입력에 없거나 근거가 그 항목의 것이 아니면 `ValueError`, 근거 없는 항목이면 `None`(조용히 뺌). 요약 끝의 같은 검사는 두지 않는다 |
| 2 | 같은 파일 `to_summary_reading` | 인용마다 예외를 격리해 버리고 사유를 모은다. 남은 문장이 없고 거절이 있으면 첫 사유로 올린다(최악이 지금 동작). 어댑터 `outputs/project_summary.py` 는 모델 출력을 `ProjectSummaryDraft` 로 옮기기만 한다 |
| 3 | `infrastructure/agent/analysis/project.py` | 버린 수를 `metrics.count_dropped`(실행 지표 줄·`evidence_dropped` 점수)와 경고 로그 한 줄로 남긴다 |

## 판정

- revision 이 다른 인용 하나가 섞여도 요약이 성공한다
- 인용이 전부 틀리면 지금처럼 `ValueError` 로 실패한다
- 버린 수가 실행 지표 줄과 경고 로그에 남는다

## 하지 않는 것

- `APIStatusError`(게이트웨이 오류) 재시도: 모델은 `max_retries=0` 이고 재생성은 App Server 가
  새 requestId 로 한다(docs `spec/APP-463` 의 실패 코드 절). 이 레포에서 고칠 것이 없다
