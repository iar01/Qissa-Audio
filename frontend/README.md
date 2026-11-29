# Qissa frontend

The website for Qissa's chapter intake: Next.js 16 (App Router), React 19 and Tailwind CSS 4.
Setup, architecture and decisions for the whole project are in the [root README](../README.md).

## Run it

With the API running (`docker compose up -d` from the repository root, API on port 8000):

```powershell
npm install
Copy-Item .env.example .env.local   # NEXT_PUBLIC_API_MOCK=1 runs on fake data with no API
npm run dev                         # http://localhost:3000
```

Sign in with the admin from the root `.env` (default `admin@qissa.local` / `qissa-admin`).

## Checks

```powershell
npm run lint
npx tsc --noEmit
npm test
```

## Layout

- `app/`: routes. Each page is a thin shell around a component from `components/`.
- `components/`: UI, grouped by area (`upload`, `books`, `reviews`, `record`, `deliveries`, ...).
- `lib/`: the API client (`api.ts`), types, the live event stream (`live.ts`, `useLive.ts`),
  the upload queue and pure helpers. Unit tests live in `lib/__tests__`.
- `proxy.ts`: sends visitors without a session cookie to `/login`.

## Conventions

- Colours and fonts come from the tokens in `app/globals.css` (paper, ink, one oxblood accent;
  Newsreader, IBM Plex Sans and Mono). Tailwind's default palette is switched off.
- No `style` props and no emoji in strings: `eslint.config.mjs` enforces both.
- Icons come from `lucide-react`.
