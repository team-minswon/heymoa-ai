# 프로젝트 설명 요약 교환

2026-09-09 server `feature/app-462-approved-knowledge@40179e85`와 교환한 합성 원문이다. request는 server PG Capture→HTTP가 보낸 본문이고 callback/receipt는 AI FastAPI→PG→LangChain 대역→HTTP 결과다. server-receipt는 같은 callback을 실제 server HTTP→PG로 두 번 보낸 기록이다. 원문 바이트를 유지하되, APP-569 가 요청 계약에서 `meeting` 을 지워 request 의 `"meeting":null` 을 빼고 네 기록의 `inputVersion` 을 새 입력으로 다시 계산했다. 부분 재생성을 계약에서 지우며 다섯 기록의 `"previousRunId":null` 도 뺐다. APP-922 가 콜백에서 요청이 이미 아는 칸을 지워 callback 의 `requestId` · `"noteId":null` 을 뺐다(입력 버전은 그대로다).

`test_project_summary_exchange.py`는 저장 요청을 현재 AI로 다시 실행하여 서버가 수신한 결과 형식·출처·입력 버전을 대조하고, 같은 POST에서 모델 재호출 없이 callback을 재전달하는지 검증한다. 새 실행에서 생성되는 runId/resultVersion만 과거 교환과 다르다. 이 테스트는 server를 기동하지 않으며 실제 모델 품질이나 제품 전체 통합을 검증하지 않는다.
