# Qissa Audio: chapter upload and analysis

Narrators send audiobook chapters as MP3 files. Each chapter is checked as soon as it arrives, so
a bad or repeated chapter is caught before the book goes to Audible, Apple Books or Spotify. A
retailer rejection costs Qissa two to three weeks, and finding the problem before sending is much cheaper.

For every chapter the service reports:

- its **duration**, and whether that length is an **outlier** (too short, too long, or far from
  the rest of the book),
- a **quality score from 1 to 10**, made from header checks (bitrate, sample rate, constant
  bitrate, file integrity) plus the sound levels retailers measure (peaks, loudness, noise floor, room tone),
- whether it is a **duplicate**: an exact copy (the file name and tags are ignored), the same
  recording re-exported or edited, or (experimental) the same text read again.

When the system is not sure which file a chapter should use, a person makes the choice on the
Reviews page. Each chapter then has exactly one file that would ship.

Contents: [Run it](#run-it-locally) · [Sign in](#sign-in) · [Settings (.env)](#settings-env) ·
[Upload response and checks](#what-the-upload-returns-and-how-each-check-works) ·
[Tests](#tests) · [Architecture](#architecture) · [Why Docker](#why-docker-and-what-each-volume-holds) ·
[Upload and record](#why-upload-and-record) · [Assumptions](#assumptions) ·
[Trade-offs](#trade-offs) · [What was cut](#what-was-cut-and-what-it-costs-qissa) · [With more time](#what-i-would-improve-with-more-time)

---

## Run it locally

### 1. What you need

- **Docker Desktop** (Windows or macOS) or Docker Engine with the Compose plugin (Linux).
  Compose v2 is required: the command is `docker compose`, not `docker-compose`.
- **Git**, to download the code.
- About 3 GB of free disk for the images. Nothing else is needed: Python, Node, Postgres, Redis,
  ffmpeg and Chromaprint all run inside the containers.

### 2. Download

```powershell
git clone https://github.com/iar01/Qissa-Audio.git
cd Qissa-Audio
```

You can also download the ZIP from GitHub (Code, then Download ZIP), unzip it and open a terminal in that folder.

### 3. Start everything

```powershell
docker compose up -d --build
```

The first build takes a few minutes. Later starts take seconds. A `.env` file is **optional**,
because every setting has a working default (see [Settings](#settings-env)).

Once `docker compose ps` shows every service running (or `migrate` exited with code 0):

| What | Where |
|---|---|
| The website | http://localhost:3000 |
| The API (through the load balancer) | http://localhost:8000 |
| Interactive API docs | http://localhost:8000/docs |
| Health check | http://localhost:8000/api/health |
| Metrics (Prometheus format) | http://localhost:8000/metrics |

### 4. Useful commands

```powershell
docker compose logs -f api worker          # follow the API and worker logs
docker compose up -d --scale api=3 --scale worker=3   # more API and worker containers
docker compose down                        # stop; uploads, books and users are kept
docker compose down -v                     # stop AND delete all data (database, audio, queue)
```

---

## Sign in

Every page and API route needs a signed-in user, except the health check, sign-in itself and
`/metrics` (which has its own optional token). A fresh install creates
one admin automatically:

| | |
|---|---|
| Email | `admin@qissa.local` |
| Password | `qissa-admin` |

These are local defaults only. To use your own, set `ADMIN_EMAIL` and `ADMIN_PASSWORD` in `.env`
**before the first start** (see the note under Settings). To add people, or to reset a password:

```powershell
docker compose exec api python scripts/create_user.py --email narrator@example.com --name "Sara Khan"
docker compose exec api python scripts/create_user.py --email admin@qissa.local --reset-password
```

The script asks for the password, with at least 10 characters, and does not show it while you type.

**Trying the API by hand.** Open http://localhost:8000/docs, run `POST /api/auth/login` with the
email and password above, and the browser keeps the session cookie for the other calls. With curl
(bash, macOS, Linux or Git Bash):

```bash
curl -c cookies.txt -H "Content-Type: application/json" \
     -d '{"email":"admin@qissa.local","password":"qissa-admin"}' \
     http://localhost:8000/api/auth/login
curl -b cookies.txt -F "file=@chapter-01.mp3" -F "book_title=The Silent River" \
     -F "book_id=the-silent-river" -F "chapter_number=1" http://localhost:8000/api/upload
```

`POST /api/upload` answers **201** for new audio and **200** for an exact duplicate. Errors always
have the same shape, `{"error": {"code": "not_mp3", "message": "..."}}`. When a chapter belongs to
a book, it comes back as `"status": "processing"`. The near-duplicate and retake checks then run in the
background worker. The site updates by itself, and from a script you poll `GET /api/uploads/{id}`.

---

## What the upload returns, and how each check works

The brief's four requirements live in a few small files. Reading them is enough to judge the core:
`api/upload.py` (the endpoint), `services/upload_service.py` (the workflow),
`analysis/quality.py`, `analysis/outlier.py`, `analysis/tags.py` (the audio-only hash) and
`storage.py`, all under `backend/app`.

### The response

A new chapter (`201 Created`):

```json
{
  "upload_id": "8f3c2a1e-5b7d-4c9e-9f10-2d6b8a4e7c31",
  "filename": "chapter-03-final.mp3",
  "book_id": "the-silent-river",
  "book_title": "The Silent River",
  "chapter_number": 3,
  "chapter_title": "The River at Night",
  "uploaded_at": "2026-11-29T15:10:00Z",
  "status": "processing",
  "sha256": "9b74c9897bac770ffc029102a200c5de...",
  "duration": { "seconds": 1834.6, "formatted": "30:34", "is_outlier": false, "outlier_reason": null },
  "quality": {
    "score": 8,
    "meets_retail_spec": false,
    "issues": ["Bitrate is 128 kbps. Retailers require at least 192 kbps."],
    "sound_checked": false,
    "signals": { "bitrate_kbps": 128, "bitrate_mode": "CBR", "sample_rate_hz": 44100, "channels": 1,
                 "mpeg_version": "1", "layer": 3, "size_bytes": 29353600 }
  },
  "duplicate": { "is_duplicate": false, "match_type": null, "original_upload_id": null },
  "review": { "required": false }
}
```

The same audio sent again under another name, or with new tags, comes back as `200 OK` with
`"status": "duplicate"` and a reference to the original:

```json
"duplicate": {
  "is_duplicate": true,
  "match_type": "exact",
  "original_upload_id": "8f3c2a1e-5b7d-4c9e-9f10-2d6b8a4e7c31",
  "original_filename": "chapter-03-final.mp3",
  "original_uploaded_at": "2026-11-29T15:10:00Z",
  "original_book_id": "the-silent-river",
  "original_chapter_number": 3
}
```

The full schema, every field and every error code are in http://localhost:8000/docs.

| Status | Code | When |
|---|---|---|
| 201 | | New audio, stored and analysed |
| 200 | | Exact duplicate. Nothing new is stored, and the attempt is still recorded in the history |
| 400 | `not_mp3` | The file doesn't parse as MPEG audio, whatever its name says |
| 401 | `not_signed_in` | No session cookie |
| 413 | `file_too_large` | Over `MAX_UPLOAD_MB`, refused while streaming, before the whole file arrives |
| 422 | `invalid_request` | A bad form field, such as a `book_id` that isn't a lowercase slug |
| 429 | `rate_limited` | Over `UPLOADS_PER_MINUTE`. `Retry-After` says when to try again |

### Duration and the outlier rule

The duration is read from the MP3 headers (mutagen), in seconds and as `m:ss` or `h:mm:ss`. A
chapter is an outlier when **either** rule fires, and `outlier_reason` says which:

1. **Absolute:** shorter than 60 seconds, which is almost always a test clip or a bad export, or
   longer than 120 minutes, which is ACX's limit for one file.
2. **Relative to its book:** under half or over twice the **median** of the book's other active
   chapters, once the book has at least 3. The median is used instead of the mean so one odd
   chapter doesn't move the bar for the rest, and 3 chapters is the fewest that give a meaningful middle.

A chapter is judged against the chapters that came before it. Earlier chapters are not re-flagged
when later ones change the median (see [What was cut](#what-was-cut-and-what-it-costs-qissa)).

### Quality score (1 to 10)

The reference is the ACX audio spec, which Audible publishes and the other retailers accept: MP3 at
192 kbps or more, constant bitrate (CBR), 44.1 kHz. A retailer rejects a book for exactly these, so
they are the signals that predict a rejection, and all of them can be read from the file headers.

| Signal | Points | Rule |
|---|---|---|
| Bitrate | 0 to 4 | 192 kbps or more: 4. 160 or more: 3. 128 or more: 2. 96 or more: 1. Lower: 0 |
| Sample rate | 0 to 3 | 44.1 kHz: 3. 48 kHz: 2 (good audio, but not the retail target). 32 kHz or more: 1. Lower: 0 |
| Bitrate mode | 0 to 2 | CBR: 2. VBR or ABR: 0.5, because ACX refuses variable bitrate even when it sounds fine |
| Encoding and size | 0 to 1 | MPEG-1 Layer III, and the audio size matches bitrate times duration. A mismatch points to a truncated or corrupt export |

The total is rounded and clamped to 1 to 10. Every failed rule also adds an issue in plain words,
and `meets_retail_spec` is true only when bitrate, sample rate and CBR all meet the spec. For Qissa,
that yes or no and the list of issues are more useful than the number itself.

**Why bitrate counts most:** it is the strongest predictor of audible compression artefacts, and it is a hard retail minimum.
**Why sample rate:** below 44.1 kHz speech loses clarity in the "s" sounds, and a wrong rate is a common rejection reason.
**Why file size:** a size that doesn't match the headers catches broken exports, which play badly in retail players.

**Sound levels.** For chapters of a book, the worker also measures what ACX checks by ear: peaks
(-3 dB at most), average level (-23 to -18 dB RMS), noise floor (-60 dB or quieter) and room tone
at both ends. These are measured with ffmpeg's `astats` and `silencedetect` filters, which are simple
measurements, not machine learning. Each broken rule costs 2 points, and `sound_checked` becomes
true. This goes a little past "headers only", because a chapter that scores 10 on its headers can still be
rejected for loudness, and that is Qissa's most expensive mistake.

### Duplicate detection

- **Content, never the name.** The SHA-256 is computed while the file streams in. It covers the audio
  frames only, with ID3 and APE tags at either end left out, so a renamed or re-tagged copy still
  matches. The name is stored for display only.
- **The database decides.** Each unique piece of audio is one row in `audio_files`, with a unique
  index on its hash. `INSERT ... ON CONFLICT (sha256) DO NOTHING RETURNING id` either creates it
  or finds the original, in one statement. Ten identical uploads at the same moment, on different
  containers, give exactly one original and nine duplicates. A "check first, then insert" in code would let several through.
- **Every attempt is kept.** `uploads` has one row per attempt, duplicates included, so the
  history shows who sent a copy and when. The bytes are stored once.
- **Beyond the brief:** near-duplicates (the same recording re-exported or edited) and re-reads are
  separate, later checks in the worker, described under [Architecture](#architecture). The exact
  check doesn't depend on them.

---

## Settings (.env)

Docker Compose reads a file named `.env` next to `docker-compose.yml`, if it exists. To change a setting:

```powershell
Copy-Item .env.example .env      # PowerShell
cp .env.example .env             # bash
```

Edit the values, then apply them with `docker compose up -d` (add `--build` after code changes).

| Variable | Default | What it does |
|---|---|---|
| `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` | `qissa` / `qissa` / `qissa` | Database account and name, used by Postgres, PgBouncer, the API, the worker and the migrations |
| `POSTGRES_PORT` | `5432` | Port of Postgres **on your machine**, for a database tool |
| `API_PORT` | `8000` | Port of the API (the load balancer) on your machine |
| `WEB_PORT` | `3000` | Port of the website on your machine |
| `REDIS_PORT` | `6380` | Port of Redis on your machine. It is not 6379, so it never clashes with a Redis you already run (for example in WSL) |
| `MAX_UPLOAD_MB` | `300` | Largest chapter accepted. A bigger file gets `413 file_too_large` |
| `LB_MAX_BODY_MB` | `320` | Largest request the load balancer lets through. Keep it **above** `MAX_UPLOAD_MB` |
| `WEB_CONCURRENCY` | `2` | Uvicorn worker processes in each API container |
| `WORKER_CONCURRENCY` | `4` | Chapters one worker container analyses at once |
| `PGBOUNCER_POOL_SIZE` | `25` | Real Postgres connections shared by all API and worker processes |
| `PG_SHARED_BUFFERS` / `PG_EFFECTIVE_CACHE` | `256MB` / `768MB` | Postgres memory. Use about 25% and 75% of RAM on a bigger machine |
| `ADMIN_EMAIL` / `ADMIN_PASSWORD` / `ADMIN_NAME` | `admin@qissa.local` / `qissa-admin` / `Admin` | The first admin, created only while there are no users |
| `COOKIE_SECURE` | `0` | `1` sends the session cookie over HTTPS only. Use `1` when the site is served over HTTPS |
| `UPLOADS_PER_MINUTE` | `300` | Uploads per user per minute. `0` turns the limit off, which the load test needs |
| `RETIRED_RETENTION_DAYS` | `30` | Days a replaced chapter file is kept, so it can be restored, before the nightly cleanup deletes it. `0` keeps them forever |
| `LOG_FORMAT` | `json` | `json` writes one object per line with the request ID. `text` is easier to read by eye |
| `LOG_LEVEL` | `INFO` | `DEBUG` also logs the health and metrics requests |
| `METRICS_TOKEN` | empty | When set, `GET /metrics` needs `Authorization: Bearer <token>` |
| `QISSA_REGISTRY` / `QISSA_TAG` | unset | Run images that CI published instead of building them. Leave them unset on your machine |

**Things that are easy to get wrong:**

1. **Only the variables in the table reach the containers.** `docker-compose.yml` passes each one
   on by name. The backend has more settings, such as the outlier limits and duplicate thresholds in
   `backend/app/config.py`, but writing `OUTLIER_MIN_SECONDS=30` into `.env` changes nothing. To
   change one of those, add it under `x-api-env` in `docker-compose.yml`.
2. **`ADMIN_*` is used once.** The admin is created on the first start, when the users table is
   empty. Changing `ADMIN_PASSWORD` later does nothing. Use `scripts/create_user.py --reset-password`.
3. **`POSTGRES_*` is also fixed at the first start.** Postgres writes the user and password into its
   data volume when it starts the first time. If you change `POSTGRES_PASSWORD` afterwards, the
   other services use the new password and the database still expects the old one. Either change it
   in the database as well (`ALTER USER`), or reset with `docker compose down -v`, which **deletes all data**.
4. **The port variables only change the ports on your machine.** The containers keep talking to each other on
   their own fixed ports: Postgres 5432, PgBouncer 6432, Redis 6379 and the API 8000. If 5432 is
   already taken by a Postgres on your machine, set `POSTGRES_PORT=5434` (any free port). The app is not affected.
5. **The URLs inside the containers are built for you.** `DATABASE_URL` and `REDIS_URL` are built in
   `docker-compose.yml` from the variables above. Don't put them in the root `.env`, because Compose ignores them there.
6. **A variable set in your terminal beats `.env`.** After `$env:UPLOADS_PER_MINUTE=0` in PowerShell,
   every `docker compose up` from that window uses 0, until you run `Remove-Item Env:UPLOADS_PER_MINUTE`
   or close the window.
7. **`COOKIE_SECURE=1` on plain HTTP breaks sign-in** on any address except localhost, because the
   browser won't send the cookie back. Leave it at `0` unless the site is behind HTTPS.
8. **Never commit `.env`.** It is in `.gitignore`. Only `.env.example` is committed, and its passwords
   are for local use. Change them on a real server.
9. **The other example files are only for running without Docker.** `backend/.env.example`
   (copied to `backend/.env`) is for running the API with Python on your machine. `frontend/.env.example`
   (copied to `frontend/.env.local`) is for `npm run dev`, and `NEXT_PUBLIC_API_MOCK=1` there runs the
   site on fake data with no API. Docker uses neither.

---

## Tests

The tests run in Docker, so they get the same ffmpeg and Chromaprint (`fpcalc`) as production.
The test database is a throwaway Postgres in memory (the `db-test` service), so your data is never touched.

```powershell
# Backend: unit and integration tests, against a real Postgres and Redis
docker compose --profile test run --rm --build tests

# The same suite with every query going through PgBouncer, as in production
docker compose --profile test run --rm --build tests-pgbouncer

# Frontend: lint, types and unit tests (needs Node 22 on your machine)
cd frontend
npm ci
npm run lint
npx next typegen
npx tsc --noEmit
npm test
cd ..
```

- **Unit tests** (`backend/tests/unit`) cover the pure rules: the quality score, outliers, the
  audio-only hash, fingerprint alignment, voice matching, keeper choice, ISBN checks, levels and logging.
- **Integration tests** (`backend/tests/integration`) run the real app against real Postgres. They
  cover uploads, exact duplicates (including 10 identical uploads at the same instant), near-duplicates
  and reviews (including two people choosing at once), books, recordings, deliveries, sign-in and
  rate limits, cleanup and metrics.
- The test MP3s are a few seconds long and are made by `backend/scripts/make_fixtures.sh`.

**Load test.** Start the stack with the upload limit off, then fire parallel uploads plus a race of
identical files at it. It exits with an error if a request failed or a duplicate slipped through.

```powershell
$env:UPLOADS_PER_MINUTE=0; docker compose up -d --build
docker compose --profile test run --rm --build tests python scripts/load_test.py --url http://lb:8000
Remove-Item Env:UPLOADS_PER_MINUTE; docker compose up -d
```

`scripts/upload_book.py` does the same with a real folder of chapters (its usage is at the top of the file).

**Checks before commit.** `.pre-commit-config.yaml` runs ruff, eslint, prettier, tsc and hygiene
checks on `git commit`, and vitest on `git push`. It also blocks real audiobooks and `.env` files
from being committed. To set it up once:

```powershell
python -m pip install -r backend/requirements-dev.txt
python -m pre_commit install
cd frontend; npm ci; cd ..
```

**CI.** `.github/workflows/ci.yml` runs the same checks, then the backend suite (both directly and
through PgBouncer), the frontend build, and the Docker image builds, with pip, npm, Next.js and
Docker layer caches. On the default branch it publishes the images to GitHub Container Registry,
and it deploys over SSH when the `DEPLOY_HOST` secret is set.

---

## Architecture

```
 Browser (Next.js site, :3000)
   |  /api/* is forwarded by Next.js, so the browser talks to one origin (no CORS)
   v
 lb: nginx (:8000)  least connections, streams request bodies straight through
   |
   v
 api: FastAPI x N containers, each with WEB_CONCURRENCY Uvicorn processes
   |  1. stream the upload to a temp file in 1 MB pieces, hashing as it goes
   |  2. refuse it early if it is too large or not MPEG audio
   |  3. read the MP3 headers: duration, bitrate, sample rate, mode -> score, outlier flag
   |  4. INSERT ... ON CONFLICT (sha256): new audio, or an exact duplicate
   |  5. new audio for a book: status "processing", job queued in Redis, answer returned
   v                                              v
 pgbouncer -> Postgres                          Redis: job queue (arq), live events (pub/sub),
 (books, uploads, reviews, users,               rate-limit counters
  recordings, deliveries, ...)                    |
   ^                                              v
   +------------------------------------- worker x N containers
                                            - Chromaprint fingerprint, compared with every
                                              chapter of the book (near-duplicates, edits)
                                            - voice match for re-reads (experimental)
                                            - loudness, peaks, noise floor (ffmpeg)
                                            - settles the chapter: active, or waiting for a
                                              person's choice; publishes the event
                                            - nightly storage cleanup (03:30 UTC)

 audio_data volume: MP3s at ab/cd/<sha256>.mp3, covers, recording chunks, temp files
```

**Backend layers** (`backend/app`). Each layer calls only the one below it:

- `api/`: HTTP only. It parses the form or JSON, sets status codes and holds the response models.
- `services/`: the workflows (uploading, deciding a chapter, reviews, books, recordings,
  retail packages, cleanup). They coordinate storage, analysis and the database.
- `analysis/`: pure functions and small wrappers around `fpcalc` and `ffmpeg`, such as
  `score_quality`, `is_outlier`, `compare` (fingerprint alignment) and the audio-only hash. Most unit tests target this layer.
- `storage.py`: content-addressed files on the volume. It is the only code that knows where the bytes live.
- `db/`: SQLAlchemy models. Alembic migrations are in `backend/alembic/versions`.

**The checks.**

| Check | How | Result |
|---|---|---|
| Duration outlier | Under 60 s or over 120 min (ACX's limit per file), or under 0.5x or over 2x the **median** of the book's other active chapters, once the book has 3 or more | Flag and reason |
| Quality score | Bitrate (0 to 4 points), sample rate (0 to 3), constant bitrate (0 to 2), file integrity (0 to 1), against the ACX spec: 192 kbps or more, CBR, 44.1 kHz. Each broken sound rule (peaks above -3 dB, RMS outside -23 to -18 dB, noise floor above -60 dB, no room tone) costs 2 points. The score is clamped to 1 to 10 | Score, pass or fail for the retail spec, and the issues in plain words |
| Exact duplicate | SHA-256 of the **audio frames only**: ID3 and APE tags are left out, so a renamed or re-tagged copy still matches. A unique index decides, so parallel uploads are safe | Points to the original. Nothing is stored twice |
| Near-duplicate or edit | Chromaprint fingerprint of the whole file, lined up against every active chapter of the book. 95% shared audio or more counts as the same recording, 70% or more as a revised version, and the review shows which seconds changed | A review: keep new, keep existing, or keep both |
| Same chapter number taken | One indexed query | A review |
| Re-read of the same text (experimental) | Noise-gated MFCCs compared with dynamic time warping, against a baseline | A review only, never an automatic decision |

**Choosing the file to keep.** Each chapter has at most one `active` upload, which a partial
unique index enforces. Other versions are `pending_review`, `superseded`, `rejected` or
`duplicate`, and they stay in the history. The system recommends a keeper: the higher score, then
the one that meets the retail spec, then the newer one. The review row is locked during the choice
(`SELECT ... FOR UPDATE`), so two people choosing at once can't both win. Outlier medians, book
pages and retail packages read only `active` chapters.

**Beyond the brief.** The brief only asked for the checks above, but the rest of the path to a
retailer is built too:
- Books and authors, with covers, chapter order and typo-tolerant search.
- Recording in the browser.
- A retail readiness check per retailer (ACX, Apple Books, Spotify).
- A downloadable package for each retailer's portal, and a tracker for what was sent.

Retailers have no public upload API, so the last step is a person using their portal.

**Live updates.** The worker publishes events on Redis. `GET /api/events` streams them to the
browser (Server-Sent Events), so pages refresh by themselves when a chapter is decided.

**Observability.** Logs are JSON lines that carry the request ID, and the same ID is passed on to the
background job. Prometheus metrics are at `/metrics` on the API and on port 9100 in each worker
container. Each response has an `X-Request-ID` header to quote when something goes wrong.

---

## Why Docker, and what each volume holds

The service needs more than Python. It needs Postgres, Redis, `ffmpeg` (decoding, levels, encoding
recordings) and Chromaprint's `fpcalc` (fingerprints). The versions of these change the results,
so a narrator's machine, CI and a server should all run the same ones. Docker makes it one command
on any machine with the same binaries everywhere, and the tests run in the production image.

| Service | Role |
|---|---|
| `db` | PostgreSQL 16, tuned for many small writes |
| `pgbouncer` | Pools connections in transaction mode, so many API and worker processes share a few real Postgres connections |
| `migrate` | Runs the Alembic migrations once, then exits. The API and worker wait for it, so scaled containers never race on a migration |
| `api` | FastAPI. It has no port of its own, so it can be scaled behind `lb` |
| `lb` | nginx in front of every API container |
| `worker` | Background jobs (same image as the API) |
| `redis` | Job queue, live events and rate-limit counters |
| `web` | The Next.js site |

**Where the data lives:**

- **`pgdata` volume (Postgres): everything that is logic and state.** This covers books, authors, uploads and
  their statuses, analysis results, fingerprints, reviews and decisions, users and sessions,
  deliveries, and the **recording checkpoints**. Each chunk the browser sends while recording is a row
  with its position and elapsed time, so a closed tab or a lost connection resumes exactly where it stopped.
  Postgres is the source of truth because these rules need transactions and constraints: one active
  file per chapter, one winner when two people choose, and one original when ten copies arrive at once.
- **`audio_data` volume: the bytes.** Chapter MP3s, covers, recording chunks and temp files. Audio
  stays out of the database on purpose. A book is several GB, and keeping it in Postgres would slow
  backups, replication and restores, and every read would go through the database. Files are stored
  by content (`ab/cd/<sha256>.mp3`), so the same audio is never stored twice. A file written just before a failed
  database insert is harmless, because the next upload reuses it or the nightly cleanup removes it.
- **`redis_data` volume (Redis, append-only file):** the job queue survives a restart. If Redis ever loses a job
  anyway, the worker's sweep re-queues any upload still "processing" after two minutes.

---

## Why upload and record

Audiobook chapters are edited before they ship. Narrators cut mistakes, re-record lines, master the
levels and export the result. That editing happens in an audio editor (a DAW such as Audacity, Reaper or
Pro Tools), and Qissa is not one and should not try to be. So the main path is **uploading the finished
MP3**: it fits how narrators and studios already work, it keeps their quality, and the service's job is to check
it and choose the right version, not to produce it.

Recording in the browser is the extra, for when there is no editing to do: a short pickup, or a missing line
added to the end of a chapter (with an undo). It saves every few seconds, survives a closed tab, and
turns the result into a retail-spec MP3 (44.1 kHz, 192 kbps CBR) that goes through exactly the same
checks as an upload. It may look over-engineered next to the brief. The upload path does not depend on it,
and it covers the cases where opening an editor and exporting a file is more work than the fix itself.

The browser allows microphone access only on `localhost` or over HTTPS.

---

## Assumptions

- One upload is one chapter. Chapters are never split or detected automatically.
- MP3 is the delivery format, as the retailers ask. Anything that doesn't parse as MPEG audio is refused,
  whatever its file name says. The cap is 300 MB per file, which is more than a two-hour chapter at 192 kbps.
- The ACX audio requirements are the quality reference, because Spotify and most other retailers accept the same files.
- `book_id` is a lowercase slug (`the-silent-river`). An upload with an unknown `book_id` creates that book.
- The same audio sent to a **different** book is almost always the wrong file. It is reported as a
  duplicate unless it is sent on purpose (`allow_other_book=true`, for an omnibus or shared credits).
- An exact duplicate never needs a person, because the files are identical. A near-match always does,
  because a re-export can be a deliberate fix.
- A person, not the system, makes the final choice. Nothing is deleted when a choice is made, and a replaced
  chapter can be restored for `RETIRED_RETENTION_DAYS`.
- One region and one Docker host (see trade-offs). Times are stored in UTC.
- Accounts are created by an admin. There is no public sign-up.

---

## Trade-offs

- **Heuristics, not machine learning.** As the brief asked, the score uses header checks plus the sound levels ffmpeg
  measures. It cannot hear a mispronounced word, mouth noise or a page turn.
- **The quick checks answer at once, and the slow ones run in the background.** Duration, the score from the headers and
  exact duplicates are in the upload response. Fingerprinting a two-hour chapter takes about 20 seconds,
  so it runs in the worker, and a chapter of a book first comes back as "processing". That costs a queue,
  a worker and live updates, but an upload never waits on another one's analysis.
- **One Docker host for the files.** Every API and worker container mounts the same `audio_data` volume,
  so they must all run on one machine. Moving to S3 or MinIO only changes `storage.py`, and the steps are written in its
  docstring. That is the step for running on several machines.
- **Near-duplicates are searched within the book.** It is fast and keeps false matches low, but a
  re-export filed under the wrong book is only caught when it is an exact copy.
- **Retake matching is experimental.** Its threshold rests on three real same-text pairs from one
  narrator and one microphone, plus synthetic tests. The evidence and what was never measured are
  in `backend/app/analysis/voice.py`. That is why a match only opens a review, and why `take_matching` can be turned off.
- **Thresholds are tuned on fixtures**, not on Qissa's real catalogue. A wrong flag costs a person a click.
  A miss can cost a rejection.
- **Fixed-window rate limits that fail open.** If Redis is down, uploads and sign-in carry on without limits
  rather than locking everyone out.
- **Retail delivery is a guided handoff.** The package and the checklist are generated, but a person
  uploads to each portal and reports the status, because the retailers offer no API for it.
- **More than the brief asked for.** The brief values simplicity, and this project goes further: books, browser recording, near-duplicates, retail packages, a queue, a load balancer and PgBouncer. Each extra was added for a real failure Qissa would otherwise hit, and each one sits in its own module. The four required checks run without the extras. Reviewers who want only the core can read the files listed under [What the upload returns](#what-the-upload-returns-and-how-each-check-works).
- **Postgres over MySQL or SQLite.** `INSERT ... ON CONFLICT ... RETURNING`, partial unique indexes and
  JSONB make the duplicate and "one active file" rules single statements. SQLite handles many writers poorly.

---

## What was cut, and what it costs Qissa

| Cut or limited | What it costs Qissa |
|---|---|
| No check of the spoken content (wrong word, missed line, page turns, mouth clicks) | A chapter can pass every check and still be rejected, or reach listeners with a mistake. A person still has to listen before release |
| Near-duplicates are only searched within the same book | A re-export filed under the wrong book is only caught when it is an exact copy, so a repeated chapter could ship in two books |
| Retake matching rests on very little real data | It may miss re-reads by other narrators or microphones, or flag two different chapters. It only opens a review, so a wrong flag costs a click, but a miss can cost a rejection |
| Thresholds are tuned on test fixtures, not on Qissa's catalogue | Some edited re-exports may not be flagged until the thresholds are set from real books |
| Earlier chapters aren't re-checked when the book's median changes | A short chapter uploaded first is only flagged by the absolute rule |
| No book-level checks: missing or repeated chapter numbers, mono and stereo mixed, loudness that jumps between chapters | These are rejected as a whole book, and today a person has to spot them on the book page |
| Files live on one machine's volume | One host, so no high availability. A lost disk loses the audio unless the volume is backed up |
| No automatic backups of Postgres or the audio volume | They must be set up on the server before real use. Without them a disk failure loses work |
| No retailer API or SFTP upload | A person still uploads each package to each portal by hand. The package and checklist make it quick, but not automatic |
| No virus scan of uploaded files | Files are parsed as MP3 and never executed, which limits the risk, but a scan belongs in front of a real deployment |
| Sign-in is email and password only, with two roles (admin and member). There is no password reset by email | An admin resets passwords by hand. Studios can't use single sign-on |

---

## What I would improve with more time

1. **Object storage** (S3 or MinIO) with presigned uploads and downloads, so the API never carries the bytes
   and the stack can run on several machines.
2. **Calibrate retake matching on real data:** a few dozen re-takes and different chapters per narrator,
   several microphones and languages. Then set the threshold per narrator, or replace it with speech-to-text
   comparison of what was said.
3. **Catalogue-wide near-duplicate search** with an inverted index over fingerprint codes, to catch a chapter filed under the wrong book.
4. **Book-level checks:** missing or repeated chapter numbers, mono and stereo mixed in one book,
   inconsistent loudness between chapters, and earlier chapters re-checked when the book's median changes.
5. **Content checks a heuristic can't do:** clipping and mouth clicks, plosives, long silences inside a
   chapter, and a spoken-text check against the manuscript.
6. **Roles and an audit trail:** separate narrator, reviewer and admin permissions, a record of who
   changed what, password reset by email, and single sign-on for studios.
7. **Real retailer integrations** wherever a retailer offers an API or SFTP, instead of the manual handoff.
8. **Operations:** dashboards and alerts on the metrics, error tracking, database backups with
   tested restores, and end-to-end browser tests (Playwright) in CI.
9. **Accessibility and translation review** of the site with real narrators.
