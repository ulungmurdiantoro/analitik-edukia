FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY analitik_edukia ./analitik_edukia

RUN useradd --create-home --uid 10001 olah
USER olah

ENTRYPOINT ["python", "-m", "analitik_edukia"]
CMD ["jalankan"]
