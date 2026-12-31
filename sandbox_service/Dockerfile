FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /srv/sandbox

# Dedicated unprivileged non-root user
RUN groupadd --gid 10002 sandbox && \
    useradd --uid 10002 --gid sandbox --no-create-home --shell /usr/sbin/nologin sandbox

COPY server.py /srv/sandbox/server.py
RUN chown root:sandbox /srv/sandbox/server.py && chmod 0550 /srv/sandbox/server.py

USER 10002:10002

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health')" || exit 1

CMD ["python", "/srv/sandbox/server.py"]
