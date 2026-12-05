# Research Browser (v5.10)

Mansa Musa's built-in research browser: give him a question and he does the
reading himself — searches the web, fetches the top pages, extracts their
readable text, and writes a **research brief** from the pages he actually
read, with numbered citations to the real sources.

## Endpoints

| Endpoint | What it does |
|---|---|
| `POST /api/research/run` | Body: `{"question": "...", "language": "English", "max_sources": 5}`. Searches, fetches + extracts the top sources, synthesises the brief, saves the run, and returns it. |
| `GET /api/research/history` | Past runs (newest first): id, question, date, confidence, engine, sources read/total. |
| `GET /api/research/{id}` | One full run: question, brief, confidence, engine, notes, and every source with its URL, page title, fetch time, read/unread status + reason, and the extracted text he read. |

Runs persist locally in `backend/research.json` (last 50 kept) and are wiped
by Self-Delete along with everything else.

## How a run works

1. **Search** — keyless. DuckDuckGo first (HTML endpoint, then Lite, then
   the Instant Answer API the rest of the app uses), with Bing HTML as a
   final fallback because DuckDuckGo sometimes answers datacenter IPs with
   a challenge page instead of results. No API key, no account.
2. **Fetch + extract** — each top page is fetched and run through a
   readability-style extractor (stdlib HTML parsing: navigation, headers,
   footers, sidebars, forms and scripts are stripped; the article text is
   kept in readable blocks, capped at 20,000 characters per page).
3. **Synthesise** — the brief is written *from the fetched text only*:
   - **Gemini key configured:** model draft, then a separate verification
     pass checks the draft claim-by-claim against the sources and corrects
     or flags unsupported claims (same pattern as `/api/grounded`).
     Confidence can reach **Verified**.
   - **Another provider key:** model draft from the sources, no verifier —
     confidence capped at **Likely**.
   - **Keyless:** an extractive brief — findings are sentences taken from
     the cited pages themselves. Nothing is written from model memory.
4. **Honesty checks** — if the pages don't answer the question, the brief
   says **"I don't know"** instead of guessing. Briefs state when sources
   were **thin** (fewer than two readable pages) or **conflicting**
   (verification pass / differing figures), and every confidence label is
   one of **Verified / Likely / Unverified**.

## Honest limits

- **Read-only research.** Public pages only. He does **not** log in
  anywhere, submit forms, buy anything, post, or create accounts.
- **Blocked pages are reported, not worked around.** HTTP 401/403/429,
  login/bot/subscription walls, and script-only pages are listed as
  **unread** with the reason. There is no CAPTCHA solving, no paywall
  bypass, no aggressive retrying.
- **Research needs the internet.** With no connection, `POST
  /api/research/run` returns `{"ok": false, "offline": true, ...}` with a
  clear message pointing at the offline library, which keeps working.
- Extraction is readability-*style*, not perfect: very script-heavy pages
  may yield little text and will be reported unread rather than guessed at.
- The brief is only as good as the pages found. The Research tab shows the
  extracted text of every source ("Read what he read") precisely so the
  owner can judge the evidence directly.
