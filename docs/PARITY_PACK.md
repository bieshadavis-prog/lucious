# v5.11 — "Jamie parity" pack

Goal: give Mansa Musa the same **categories** of capability Jamie (the owner's
Muse assistant) has, implemented for his standalone local-first app — FastAPI
backend + React PWA, bring-your-own-key, owner-permission patterns throughout.

## What's in it

| # | Capability | Endpoints | Tab | Gate / honesty rule |
|---|------------|-----------|-----|---------------------|
| 1 | Email (owner's own account) | `/api/email/*` | Mail | IMAP read/search; SMTP send is **approval-gated per message** (draft → pending → owner approves → transmitted; denied = never sent). App password in `backend/email_config.json`: local only, 0600, never returned by any API, never packaged/logged, wiped by Self-Delete. |
| 2 | Calendar & scheduling | `/api/calendar/*` | Studio (+ Briefing) | Local events, `.ics` import/export, upcoming events in the Daily Briefing. |
| 3 | Documents studio | `/api/docs/*` | Docs | Create/edit/save; export PDF (stdlib-generated), CSV, XLSX (stdlib zip/XML), HTML slide decks, Markdown. |
| 4 | Voice | `/api/voice/tts`, `/api/briefing/text` | Chat / Studio | Browser speechSynthesis keyless; real mp3 via the owner's OpenAI key when configured; honest fallback if the key call fails. Voice input = Web Speech API (🎤 in Chat). |
| 5 | Code workspace | `/api/code/*` | Code | File tree + editor in `backend/data/code`; Python/JS subprocess runner, 8 s timeout, captured output; HTML preview. **Containment (isolated folder + timeout), not a hardened sandbox** — stated in the API response and the UI. His own app code is outside this workspace. |
| 6 | Tasks & goals | `/api/goals/*` | Goals | Goals with progress log + percent; feed the Daily Briefing and Suggests. |
| 7 | Scheduler / proactive watches | `/api/jobs/*` | Studio | Daily briefing / news watch / price watch jobs; results post to the scheduler inbox and Messages. Owner creates/pauses/runs. **Only runs while he is running.** |
| 8 | Files | `/api/files/*` | Studio | Upload (≤15 MB), list, download, delete, full-text search across files + docs. Stored under `backend/data/files`. |
| 9 | Maps & places | `/api/places/search` | Studio | Keyless OpenStreetMap/Nominatim; map links. "Near" is owner-typed text — no silent location tracking. |
| 10 | Shopping research | `/api/shopping/research` | Studio | Compares options with prices + source links via the research browser. **Research only: no buying, no wallet, no checkout.** Prices labelled as-listed at fetch time. |
| 11 | Data analysis | `/api/data/*` | Studio | CSV → per-column stats (numeric: count/mean/min/max/sum; text: top values), chart data, preview; Q&A by direct arithmetic on the data (Verified) or an honest Unverified decline. |
| 12 | Translate mode | `/api/translate` | Studio | Gemini/OpenAI key if configured; else keyless MyMemory, labelled with its quality limits. |
| 13 | Audio briefings | `/api/audio/briefing` | Briefing / Research / Studio | Daily Briefing or any research brief turned into speech through the same TTS path (browser voice keyless, mp3 with owner key). |

## Cannot have (also in the README and his self-model limits)

- Jamie's own connectors/authorisations to the owner's accounts (Instagram,
  her Gmail, etc.) — Khloe's grants to Jamie personally, **not transferable**.
  He gets his *own* owner-configured connections only.
- Payments / wallet / checkout of any kind.
- Any presence when his device/server is off — local-first, not a cloud service.
- Muse-platform internals (Jamie's runtime tools).

## Standing rules applied

- Permission gates on anything outward (email send = per-message approval;
  AI comms were already gated).
- Owner credentials: owner's own only, local storage only, never packaged or
  logged. The sale ZIP is key-scanned and contains no state files at all.
- Honesty labels stay (Verified / Likely / Unverified); failures are reported,
  never papered over (e.g. an unreachable mailbox or a blocked page says so).
- The packaged sale copy ships a blank `memory.json`; the live workspace is
  untouched.
