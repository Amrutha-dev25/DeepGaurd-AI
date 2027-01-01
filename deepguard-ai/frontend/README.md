# DeepGuard AI: Frontend

React 19, TypeScript, Vite and Tailwind CSS.

## Structure

```
src/
├── main.tsx                 Entry point
├── app/
│   ├── App.tsx              Active tab, shared state, page switching
│   └── ErrorBoundary.tsx    Message instead of a blank page after a crash
├── pages/                   One file per tab: Home, Samples, Investigation, Contact
├── components/              Reusable, no backend calls
│   ├── common/              AlertMessage, FadeInSection
│   ├── layout/              Header, Footer, background, page fade
│   └── evidence/            Media viewer, markers, tooltip, diagnostic buttons
├── features/                Everything specific to one task
│   ├── home/                The four home page sections
│   ├── samples/             Sample cards, report window, sample data
│   ├── upload/              UploadZone
│   ├── investigation/       useInvestigation, progress bar, report
│   ├── reports/             PDF export
│   └── contact/             Disabled form and placeholder details
├── services/                The only code that talks to the backend
│   ├── apiClient.ts         Base URL, errors
│   ├── analysisService.ts   analyzeMedia(file)
│   └── analysisMapper.ts    Backend JSON to MediaReport
├── types/                   api.ts (backend JSON), media.ts, navigation.ts
├── utils/                   verdict.ts, verdictStyles.ts
└── styles/                  index.css (Tailwind)
```

Imports go one way: `app` → `pages` → `features` → `components`, `services` → `utils`, `types`.

## Commands

| Command | Does |
|---|---|
| `npm ci` | Install the locked packages |
| `npm run dev` | Dev server on http://localhost:3000 |
| `npm run build` | Production build in `dist/` |
| `npm run lint` | ESLint |
| `npm run typecheck` | TypeScript, strict mode |
| `npm test` | Unit tests |
| `npm run test:e2e` | Browser tests against the real backend, forced offline |

The browser tests start their own servers on ports 8010 and 5173, so they never use a backend you have running or its API keys. They need `uv sync` in `deepguard-ai/` and a browser: run `npx playwright install chromium` once, or set `PLAYWRIGHT_CHANNEL=chrome` to use your installed Chrome.

## Backend URL

`VITE_API_URL` is used first, then `VITE_API_BASE`, then `http://localhost:8000`. Copy `.env.example` to `.env` to change it.

## How an upload works

1. `UploadZone` checks the file type and calls `analyze(file, services)` from `useInvestigation`. The services are the boxes ticked in `ExternalServicesConsent`, for this file only.
2. `analysisService` posts both to `POST /api/analyze`.
3. `analysisMapper` turns the reply into a `MediaReport`.
4. `InvestigationPage` shows progress, then the report or an error.

`useInvestigation` is called in `App.tsx`, so an analysis survives a tab change.

## States

| State | Shown as |
|---|---|
| Nothing uploaded | Upload box only |
| Analysing | Progress bar. It is an animation that waits at 90%; the backend reports no real progress |
| Failed | Red message with the reason from the backend. No old report stays on screen |
| Inconclusive, unknown or missing verdict | Amber "Inconclusive". Only an explicit `real` is ever shown as genuine |
| Page crash | "Something went wrong" with a reload button |

## Where to change things

| To change | Edit |
|---|---|
| How a verdict looks or is worded | `utils/verdictStyles.ts` |
| The backend JSON | `types/api.ts` and `services/analysisMapper.ts` |
| A diagnostic button | `components/evidence/diagnostics.ts` |
| Add a page | `types/navigation.ts`, `pages/`, `App.tsx`, `Header.tsx`, `Footer.tsx` |

## Upload limits

JPG, PNG, WEBP and MP4, up to 100 MB. `features/upload/uploadLimits.ts` mirrors the backend, and a unit test fails if the two differ. If you change `MAX_FILE_SIZE_MB` in the backend's `.env`, change it here too: the backend does not report its limit.

## Content that is not real

The home page counters and the sample reports are invented, and are labelled as examples in the UI and in sample PDFs. Do not add an accuracy figure until one has been measured. The contact form is disabled because the backend has no endpoint for messages.
