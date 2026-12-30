FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY studio ./studio
COPY skills/editar-video/scripts ./skills/editar-video/scripts
ENV CORTE_JOBS=/data/corte-pronto
EXPOSE 10000
CMD ["python3", "-B", "studio/remote_server.py"]
