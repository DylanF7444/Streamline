FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir . && useradd --uid 10001 --create-home relay \
    && mkdir /data && chown relay:relay /data
USER relay
EXPOSE 8788
CMD ["python", "-m", "personal_hub.cloud_relay.server", "--host", "0.0.0.0", "--database", "/data/mailboxes.db"]
