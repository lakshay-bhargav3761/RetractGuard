# Deployment

## Containers

```bash
python -m src.download_labels          # Retraction Watch data, about 60 MB
cp .env.example .env                   # then set RETRACTGUARD_SECRET_KEY
docker compose up --build --detach
curl http://localhost:8080/api/health
```

| Service | Contents |
|---|---|
| `web` | nginx: static React build, security headers, reverse proxy for `/api` |
| `api` | Waitress and Flask, non-root, read-only file system, not published to the host |

Put a TLS-terminating proxy or load balancer in front of `web` for public use.

> The container files were written on a machine without Docker. The `containers` job in CI builds and starts them; treat them as untested until that job has passed.

## Without containers

```bash
pip install -r requirements.txt
cd frontend && npm ci && npm run build && cd ..
RETRACTGUARD_SECRET_KEY=... python -m backend.serve
```

Serve `frontend/dist` from any web server and proxy `/api` to port 5000. [frontend/nginx.conf](frontend/nginx.conf) is a working example.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `RETRACTGUARD_SECRET_KEY` | random per start | Signs analyses. Set it, or reports fail after a restart |
| `HOST`, `PORT`, `WEB_THREADS` | `127.0.0.1`, `5000`, `8` | Waitress |
| `RETRACTGUARD_TRUST_PROXY` | off | Set to `1` only behind a proxy that overwrites `X-Forwarded-For` |
| `RETRACTGUARD_ALLOWED_ORIGINS` | Vite dev server | Comma-separated CORS origins. Not needed when the UI and API share a host |
| `RETRACTGUARD_MAX_UPLOAD_MB` | `20` | Raise `client_max_body_size` in nginx too |
| `RETRACTGUARD_RETRACTION_WATCH_CSV` | `data/retractions.csv` | Label file |
| `OPENALEX_API_KEY` | none | Raises the daily OpenAlex budget |
| `RETRACTGUARD_CONTACT_EMAIL` | none | Sent to OpenAlex and Crossref if you set it |
| `RETRACTGUARD_API_TIMEOUT`, `RETRACTGUARD_API_RETRIES` | `10`, `3` | Outgoing requests |
| `LOG_LEVEL`, `LOG_FORMAT` | `INFO`, `json` | Logs go to standard error |

## Operations

- **Health:** `/api/health` always answers 200 while the process runs. Alert when `status` is `degraded`, which means the model or the label file is missing.
- **Monitoring:** `/api/monitoring` reports requests, errors, latency and upstream failures. nginx does not expose it publicly.
- **Logs:** one JSON object per request with the request ID, status and duration. Document text and file contents are never logged.
- **OpenAlex budget:** without a key, list queries stop after the daily budget and return at 00:00 UTC. Affected signals are then shown as unavailable.
- **Scaling:** use threads, not processes. Rate limits are kept in memory.

## Releasing a model

```bash
python -m src.download_labels --replace   # optional: newer labels
python -m src.dataset_builder --wait-for-budget
python -m src.train
python -m src.verify
python -m pytest
```

Commit the model, metrics, predictions, manifest and figures together. A test fails if they do not belong to the same run. To roll back, check out the earlier commit of `models/`. A change to feature names, order or meaning needs a new `SCHEMA_VERSION`.
