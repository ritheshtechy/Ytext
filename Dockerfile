# YText web server. Any host that runs containers can use this (Render, Railway, Fly.io, Google Cloud Run…).
FROM python:3.12-slim
WORKDIR /app
COPY ytext/requirements.txt ytext/requirements.txt
RUN pip install --no-cache-dir -r ytext/requirements.txt
COPY ytext ytext
# Speech-to-text for videos without captions is too heavy for a small server: those videos get a clear message.
ENV YTEXT_NO_SPEECH_TO_TEXT=1 PYTHONUNBUFFERED=1 PORT=8000
EXPOSE 8000
CMD ["sh", "-c", "uvicorn ytext.server:app --host 0.0.0.0 --port ${PORT}"]
