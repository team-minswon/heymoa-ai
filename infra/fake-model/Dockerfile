# 짝 실행용 최소 모델. 배포에 안 씁니다.
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim
WORKDIR /app
RUN uv pip install --system fastapi uvicorn
COPY app.py final_summary.py .
EXPOSE 8100
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8100"]
