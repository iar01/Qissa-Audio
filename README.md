# Qissa Audio: chapter upload and analysis

Narrators upload audiobook chapters as MP3s. Every chapter is checked on arrival, for its length,
its audio quality, and whether it is a copy, so a problem is caught before the book reaches Audible,
Apple Books or Spotify. One rejection costs Qissa two to three weeks.

The full explanation is in the **[detailed guide (PDF)](docs/Qissa-Audio-Guide.pdf)**: every
check, the API response, all settings, tests and the reasoning behind each decision. This README is the short version.

---

## Run it locally

**You need** Docker Desktop (or Docker Engine with Compose v2) and Git. Nothing else: Python,
Node, Postgres, Redis, ffmpeg and Chromaprint all run inside the containers.

### Download

```powershell
git clone https://github.com/iar01/Qissa-Audio.git
cd Qissa-Audio
```

### Start

```powershell
docker compose up -d --build
```

The first build takes a few minutes. No `.env` file is needed, because every setting has a working default.

| What | Where |
|---|---|
| Website | http://localhost:3000 |
| API (through the load balancer) | http://localhost:8000 |
| API docs (try every endpoint) | http://localhost:8000/docs |

### Useful commands

```powershell
docker compose ps                                     # is everything up?
docker compose logs -f api worker                     # follow the logs
docker compose up -d --scale api=3 --scale worker=3   # more API and worker containers
docker compose down                                   # stop, keeping all data
docker compose down -v                                # stop and DELETE all data
```

---

## Sign in

| Email | Password |
|---|---|
| `admin@qissa.local` | `qissa-admin` |

This admin is created on the first start. To add people or reset a password:

```powershell
docker compose exec api python scripts/create_user.py --email narrator@example.com
docker compose exec api python scripts/create_user.py --email admin@qissa.local --reset-password
```

---

## Architecture

```mermaid
flowchart LR
  B["Browser<br/>Next.js :3000"] -->|"/api/*"| LB["nginx<br/>load balancer :8000"]
  LB --> API["FastAPI<br/>N containers"]
  API -->|"SQL via PgBouncer"| PG[("Postgres<br/>all data and rules")]
  API -->|"MP3 bytes"| VOL[("audio volume<br/>ab/cd/sha256.mp3")]
  API -->|"queue"| R[("Redis")]
  R --> W["Worker<br/>N containers"]
  W --> PG
  W --> VOL
  R -.->|"live updates"| B
```

`POST /api/upload` streams the file to disk while hashing it, reads the MP3 headers, and answers
at once with the duration, the outlier flag, the quality score and the duplicate check (**201** for new
audio, **200** for an exact copy, with a reference to the original). The slower checks run in the worker.

| Check | Rule |
|---|---|
| **Duration outlier** | Under 60 s, over 120 min (ACX's per-file limit), or under half or over twice the median of the book's other chapters (once it has 3) |
| **Quality score (1 to 10)** | Measured against the ACX spec (192 kbps, CBR, 44.1 kHz), the reason retailers reject files: bitrate up to 4 points, sample rate 3, constant bitrate 2, and size matching the headers 1. Each broken loudness, peak, noise or room-tone rule costs 2 points |
| **Exact duplicate** | SHA-256 of the audio frames only, so the file name and tags never matter. A unique index in Postgres decides, so parallel uploads are safe |
| **Near-duplicate** (worker) | Chromaprint fingerprint compared with the book's chapters: catches re-exports and edits, and shows what changed |
| **Re-read** (worker) | Voice comparison for the same text read again. A person confirms the match |

When two files compete for a chapter, the system recommends one and a person chooses on the Reviews
page. Each chapter has exactly one active file, and nothing is deleted when a choice is made.

### Audio matching techniques

| Technique | Finds | Why |
|---|---|---|
| **Audio-only SHA-256** | The same file, renamed or re-tagged | Instant and exact, and a database unique index makes it safe under parallel uploads |
| **Chromaprint fingerprint + alignment** | The same recording re-exported, re-encoded or edited | The open-source standard (AcoustID). It survives bitrate and tag changes and shows which seconds changed |
| **MFCC + dynamic time warping** | The same text read again (a new take) | A new take has a new fingerprint. MFCCs follow the words, not the pitch, and time warping allows for a different pace |

Each technique runs only when the cheaper one before it found nothing.

**Why Docker.** ffmpeg and Chromaprint versions change the results, so the same images run on every
machine, in CI and in production. **Postgres** holds all data and rules: books, uploads, reviews,
users and recording checkpoints. The **audio volume** holds only the bytes, stored once per unique
audio, because audio inside the database would slow backups and every read. **Redis** holds the job
queue and the live events.

---

## Why upload and record

Qissa is not an audio editor. Chapters are cut, re-recorded and mastered in a DAW (Audacity, Reaper,
Pro Tools), so **uploading the finished MP3** is the main path. It matches how narrators already work.
Recording in the browser is an extra for short pickups and lines added to the end of a chapter. It
produces a retail-spec MP3 that goes through the same checks. The upload path doesn't depend on it.

---

## Assumptions

- One upload is one chapter. MP3 only, up to 300 MB per file.
- The ACX audio spec is the quality bar, because the other retailers accept the same files.
- An exact copy never needs a person. A near-match always does, because a re-export can be a deliberate fix.
- The same audio sent to a different book is flagged, unless it's sent on purpose (an omnibus).
- Accounts are created by an admin. One Docker host runs everything.

## Trade-offs

- **Heuristics, as the brief asked:** fast, easy to explain to a narrator, and they measure exactly what retailers check.
- **Quick checks in the request, thorough ones in a worker.** Fingerprinting a two-hour chapter takes
  about 20 s, so it runs in the background and the page updates when it finishes.
- **A local volume for the files**, as the brief allows. Moving to S3 changes one file, `backend/app/storage.py`.
- **A person confirms every near-match**, because a re-export can be a deliberate fix.
- **More than the brief asked for** (books, recording, near-duplicates, retail packages). Each extra
  is in its own module, and the four required checks work on their own.

## Scope of this release

Kept for later on purpose, so the first release stays focused on the checks that prevent rejections:
checking the spoken words against the manuscript (a person listens before release), near-duplicate
matching across different books (exact copies are already caught everywhere), book-level checks such as
chapter numbering, and scheduled backups (the data sits in standard Docker volumes, ready for the host's
backup tool). The [guide](docs/Qissa-Audio-Guide.pdf) lists each item.

## What I would improve with more time

1. Object storage (S3) with presigned uploads, so the stack can run on several machines.
2. Take matching tuned per narrator, with a transcript comparison next to it.
3. Catalogue-wide near-duplicate search, and book-level checks (chapter numbering, loudness between chapters).
4. Roles, an audit trail, password reset by email, and scheduled backups.

---

## Tests

```powershell
docker compose --profile test run --rm --build tests            # backend: unit + integration
cd frontend; npm ci; npm run lint; npx next typegen; npx tsc --noEmit; npm test; cd ..
```

The backend tests run against a real, throwaway Postgres. They include ten identical uploads sent at once, of which exactly
one must be stored. Pre-commit hooks and GitHub Actions run the same checks on every commit and push.

**Load test with real audiobooks** (`backend/scripts/load_test_library.py`, 7 cases: parallel upload, health under load,
background checks, renamed, re-tagged and cross-book copies, re-encoded near-duplicates, a 20-way race, one file per chapter).
All 7 passed on a full audiobook
(17 chapters uploaded in 1.4 s, every copy caught, exactly one file stored in a 20-way race). Results and run commands are in the [guide](docs/Qissa-Audio-Guide.pdf).

## Settings

Copy `.env.example` to `.env` only to change something, such as ports, the admin, or upload limits. Three things to know:

- `ADMIN_*` and `POSTGRES_*` only take effect on the **first** start, because they are stored in the database volume.
- Only the variables listed in `.env.example` reach the containers.
- `COOKIE_SECURE=1` needs HTTPS, or sign-in won't stick.

Every variable is explained in the [guide](docs/Qissa-Audio-Guide.pdf).
