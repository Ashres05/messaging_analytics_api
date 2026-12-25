# Messaging Analytics API

Headless Instagram and SMS analytics API with a batch ETL pipeline. Message exports are parsed into MongoDB; a FastAPI service then serves cached summary metrics and presigned S3 image URLs. Conversion from the former Anniversary Wrapped website is complete.

## Architecture

1. Place Apple Messages `sms.db` and Instagram message JSON under `etl/data/`.
2. Run the ETL parsers. They write SMS, Instagram, and summary collections to MongoDB.
3. The API reads the summary collection (in-process cache) and lists image objects in S3.

```text
sms.db + Instagram JSON  -->  ETL  -->  MongoDB
                                        |
Any HTTP client  <-----  FastAPI  <-----+
                                \
                                 S3 (presigned image URLs)
```

## Prerequisites

- Python 3.11
- [uv](https://docs.astral.sh/uv/)
- MongoDB reachable from the ETL process and the API
- AWS credentials on the default chain (env, profile, or IAM role) for S3 list and presign

## Getting started

### 1. Clone the repository

```shell
git clone https://github.com/Ashres05/messaging_analytics_api
cd messaging_analytics_api
```

### 2. Environment

Copy [`.env.example`](.env.example) to `.env` at the repo root and fill in:

| Variable | Purpose |
| --- | --- |
| `MONGODB_URI` | MongoDB connection string |
| `MONGODB_DATABASE_NAME` | Database name |
| `MONGODB_COLLECTION_SMS` | SMS messages collection (ETL write) |
| `MONGODB_COLLECTION_INSTAGRAM` | Instagram messages collection (ETL write) |
| `MONGODB_COLLECTION_SUMMARY` | Summary KPIs collection (ETL write, API read) |
| `AWS_S3_BUCKET` | Bucket that stores images |
| `AWS_S3_REGION` | Bucket region |
| `APP_PASSWORD` | Shared login passphrase (8+ characters; 15+ recommended) |
| `JWT_SECRET_KEY` | HMAC signing key. Generate with `python -c "import secrets; print(secrets.token_urlsafe(32))"` |
| `CORS_ORIGINS` | Allowed origins as a JSON list |
| `ENVIRONMENT` | `development` enables `/docs`, `/redoc`, and `/openapi.json`; `production` disables them |

Optional (code defaults if omitted): `JWT_TOKEN_EXPIRATION_SEC` (3600), `S3_IMAGE_URL_EXPIRATION_SEC` (3600, max 604800), `S3_ALLOWED_IMAGE_TYPES`.

### 3. ETL

```shell
uv sync --package etl
cp etl/config/config.yaml.example etl/config/config.yaml
```

Edit `etl/config/config.yaml`:

- `handle_id`: Apple Messages handle used to filter SMS
- Optional `key_word_groups`: named keyword cohorts counted into the summary document

Place inputs:

- `etl/data/sms.db`
- `etl/data/instagram/` (JSON message files)

Run parsers from the repo root:

```shell
uv run python etl/run_parsers.py
```

The job stages each non-empty collection, then replaces its target (`MONGODB_COLLECTION_SMS`, `MONGODB_COLLECTION_INSTAGRAM`, `MONGODB_COLLECTION_SUMMARY`). Empty parser output is skipped and leaves the existing target collection unchanged.

### 4. API (local)

```shell
uv sync --package backend
cd backend
uv run fastapi dev src/main.py
```

Use `ENVIRONMENT=development` in `.env` for interactive docs at `/docs`.

## API

Router prefix: `/api`. Login returns a JWT. Protected routes send `Authorization: Bearer <token>`.

| Method | Path | Auth | Response |
| --- | --- | --- | --- |
| `GET` | `/api/health` | None | `{"status": "healthy"}` |
| `POST` | `/api/login` | None | `{"access_token": "<jwt>", "token_type": "bearer"}` |
| `GET` | `/api/wrapped` | Bearer JWT | List of summary documents (`_id` stripped). Empty collection is `404`. |
| `GET` | `/api/images` | Bearer JWT | `[{"key": "...", "url": "<presigned GET>"}]`. Empty bucket is `404`. |

Login:

```shell
curl -X POST http://127.0.0.1:8000/api/login \
  -H "Content-Type: application/json" \
  -d "{\"password\": \"your-app-password\"}"
```

Wrapped metrics (cached in process until the process restarts):

```shell
curl http://127.0.0.1:8000/api/wrapped \
  -H "Authorization: Bearer <token>"
```

Summary fields include `sms_msg_num`, `ig_msg_num`, `num_reels_sent`, plus any `key_word_groups` cohorts from ETL config.

Images:

```shell
curl http://127.0.0.1:8000/api/images \
  -H "Authorization: Bearer <token>"
```

## Docker / Lambda

[`Dockerfile`](Dockerfile) builds an AWS Lambda Python 3.11 image for the backend. Handler: `src.main.handler` (Mangum).

```shell
docker build -t messaging-analytics-api .
```

Configure the same environment variables on the function. AWS credentials for S3 come from the Lambda execution role.

## Tests

ETL parser tests:

```shell
uv sync --package etl --group dev
uv run python -m pytest tests/etl_tests.py
```

GitHub Actions: [`.github/workflows/etl-tests-CI.yaml`](.github/workflows/etl-tests-CI.yaml) runs that suite on push and pull request to `main`.

## Status

This repository is a finished headless API and ETL pipeline. Remaining items below are out of scope.

## Out of scope / potential future work

- Docker Compose for local MongoDB and API
- Backend API tests and a backend CI workflow
- Admin endpoint to invalidate or reset the in-process `/api/wrapped` cache (today: restart the process after ETL)
- Separate production vs development MongoDB URIs (read/write vs read-only)
- Frontend or other HTTP clients
- HTTP ingest API (ingestion stays batch ETL plus local data files)
