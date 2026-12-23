FROM python:3.12-slim

WORKDIR /app

ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1

COPY requirements.txt ./

RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY DB/chunks/document_context.py ./DB/chunks/
COPY DB/schemas/roleplay.sql ./DB/schemas/
COPY evals/cases/chat_cases.json ./evals/cases/
COPY evals/baselines/chat_baseline.json ./evals/baselines/

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
