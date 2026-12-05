# LUCIUS v6.0 Merged — Full-Stack AI Assistant

Lucius is a complete, working full-stack AI assistant: a FastAPI backend and a React PWA frontend. He runs **keyless out of the box** (built-in local brain, keyless web search and image generation) and upgrades to live frontier models when the owner adds their own API keys. **No sign-up and no credit card are required to run the base version.** (The v5.9–v5.11 releases carried the name "Mansa Musa"; v6.0 returns to **Lucius** as the app name and default persona, at the owner's direction. Mansa Musa remains available as a selectable persona.)

Lucius is designed around three ideas: **independent judgment** (he has his own opinions and initiative), **simulated emotion** (a real affective model that shapes his behaviour), and **honesty** (grounded answers, confidence labels, and plainly stated limits).

---

## v6.0 — "Merged" (Omni.sentient repo + Omnova spec)

Everything from the Emergent-built **Omni.sentient** repo and the owner's **Omnova** spec, merged into Lucius on top of all v5.x features. Full merge table: **`docs/MERGE_NOTES.md`**.

- **Model router + brain status light**: chat tries **Gemini → OpenAI → local brain**; a provider failure never shows a raw error — Lucius switches brains and labels the reply's engine. The header shows a status dot (green = a real provider key configured, amber = local-brain fallback, red = backend unreachable) fed by `GET /api/brain-status`, refreshed every 30 s.
- **Accounts**: username + 4–8 digit personal PIN (`POST /api/accounts/signup`, `/api/accounts/login`); PINs are stored only as PBKDF2 hashes in `backend/data/users.json`. Per-user profile (customization, display name, learned habits) is saved server-side. The owner/default single-user flow still works without an account.
- **Developer Panel — no verification**: a Settings/Developer tab that **opens directly** (the owner's explicit order: no PIN, no identity check, no lockout). It shows provider key status (booleans only), the user list, **Lucius API keys**, connector status, and global **kill-switches** (`/api/features`: web search, image generation, research, connectors, voice — honoured immediately).
- **Lucius API keys** (`/api/apikeys`): issue/revoke keys for outside apps calling `POST /v1/chat/completions`. A full key is shown **once**; only its SHA-256 hash is stored. **While at least one active key exists, /v1 requires `Authorization: Bearer <key>` and counts usage per key; with no active keys, /v1 stays open for local use.**
- **Customization** (Settings → Customize): layout presets (**Focus / Dashboard / Compact**), panel show/hide (hardware monitor, memory, achievements), accent colour, light/dark theme, font size, **personality sliders** (playful↔serious, brief↔detailed, formal↔casual) and **custom instructions** folded into the system prompt, **habit learning** toggle (recurring words/topics counted into memory), voice picker + rate/pitch, and a stylized **avatar** (skin tone / hair / eye colour) used in FaceTime and Settings.
- **Voice mode**: **barge-in** — tapping the mic or speaking while Lucius talks cancels his speech immediately; optional continuous mode re-listens after each reply.
- **Connectors** (Connectors tab, `/api/connectors/*`): **SMS (Twilio-style)** webhook returning TwiML, **Facebook Messenger** webhook with verify-token handshake, per-channel on/off toggles, "Connect later" credential fields stored server-side (values never returned by any API), a **simulator** that runs the exact webhook path, and a log of the last 50 conversations per channel. Real sending needs the owner's own Twilio/Meta credentials — nothing is sent anywhere until those exist.
- **People messaging**: find account holders by username (`GET /api/people/search`); typing **@lucius** in any Messages thread makes Lucius reply in that thread. Existing AES-256-GCM encrypted-at-rest message storage is unchanged.
- **Internet toggle**: header switch sent with every chat; **off** = no web tools, answers come only from memory + saved knowledge, and Lucius says so when asked for live information.
- **Saved knowledge** (Studio tab, `/api/knowledge/*`): upload **.txt / .md / .pdf only** — every other type, executables included, is rejected with HTTP 400. Files live in `backend/data/knowledge/`; PDF text is extracted when `pypdf` is installed, otherwise the file is stored and honestly labelled "not read".
- **From the Omni.sentient repo**: personas **Genius, Coder, Coach, Zen** (plus Creative, Luna, Professional, Technical, Friendly, Rock, Sentient restored), the repo's **10 achievements** (First Contact, Night Owl, Early Bird, Code Master, Curious Mind, Polyglot, Note Taker, On Fire, Unstoppable, Power User), **daily chat streaks** (`/api/stats`), **daily tip** (`/api/daily-tip`), **follow-up suggestions** with every chat reply, **`[[NOTE: text]]`** inline note-saving, **sessions history** (`/api/sessions`), and a **dark/light theme** toggle.

### Emergent import notes

Lucius is a **standard FastAPI + React (Vite) app** — no platform-specific code. To run it anywhere (including Emergent): install backend deps (`pip install -r backend/requirements.txt`), start the backend (`uvicorn server:app --port 8000` from `backend/`), then build/serve the frontend (`npm install && npm run build` in `frontend/`, or `npm run dev`). All API keys are **optional** and are read **only** from environment variables (`GEMINI_API_KEY`, `OPENAI_API_KEY`, `XAI_API_KEY`, `ANTHROPIC_API_KEY`, `DEEPSEEK_API_KEY`, `MISTRAL_API_KEY`, `OPENROUTER_API_KEY`) or the secrets file outside the app folder — **no key values are in this package**. Without any key, Lucius runs fully on his local brain.

---

## v5.11 — "Jamie parity" pack

The same *categories* of capability the owner's other assistant has — rebuilt for this standalone, local-first app, with the owner's own connections and the standing permission gates. Full notes: **`docs/PARITY_PACK.md`**.

- **Email — the owner's OWN account** (Mail tab, `/api/email/*`): IMAP read/search and SMTP send using the owner's own app password, stored **only on the device** (`backend/email_config.json`, file permissions 0600, never returned by any API, never packaged, never logged, wiped by Self-Delete). **Sending is approval-gated per message**, exactly like comms: composing creates a draft or a *pending* request, and nothing is transmitted until the owner approves that exact email in the outbox. Denied items are never sent.
- **Calendar & scheduling** (Studio tab, `/api/calendar/*`): local events with **.ics import/export**, wired into the Daily Briefing.
- **Documents studio** (Docs tab, `/api/docs/*`): create/edit/save documents; export **PDF** (generated in-code, stdlib), **CSV**, **XLSX** (real spreadsheet files, stdlib), and **HTML slide decks**.
- **Voice** (`/api/voice/*`, `/api/audio/*`): spoken replies and **audio briefings** (Daily Briefing or any research brief). Keyless, the browser speaks with speechSynthesis; with the owner's OpenAI key he generates real mp3 audio. Voice input uses the Web Speech API where the browser supports it.
- **Code workspace** (Code tab, `/api/code/*`): file tree + editor in `backend/data/code`, **Python/JS runner** (subprocess, 8-second timeout, captured output) and **HTML preview**. Honest scope: an isolated folder + timeout is *containment, not a hardened security sandbox* — only run code you trust. His own app code is never edited from here.
- **Tasks & goals** (Goals tab, `/api/goals/*`): goal tracking with a progress log, feeding the Daily Briefing and Mansa Musa Suggests.
- **Scheduler / proactive watches** (Studio tab, `/api/jobs/*`): recurring jobs — daily briefing, **news watch** and **price watch** (via the research browser) — that post results to his in-app inbox and Messages. The owner creates, pauses and runs them. **They only run while he is running.**
- **Files** (Studio tab, `/api/files/*`): upload, organise, download and **full-text search** across his local files and documents.
- **Maps & places** (Studio tab, `/api/places/*`): keyless place search via **OpenStreetMap/Nominatim** with map links. "Near me" uses location text the owner types — **no silent location tracking**.
- **Shopping research** (Studio tab, `/api/shopping/*`): product comparison with prices and source links via the research browser. **Research only — no buying, no wallet, no checkout.**
- **Data analysis** (Studio tab, `/api/data/*`): upload/paste a CSV → automatic summary statistics, simple charts, and Q&A answered by arithmetic on the data itself (labelled Verified) or honestly declined.
- **Translate mode** (Studio tab, `/api/translate`): translation via a provider key when configured, else the keyless MyMemory engine — labelled either way, with keyless quality limits stated.

### What Mansa Musa cannot have (stated, not hidden)

- **Jamie's own connectors and authorisations to the owner's accounts** (Instagram, her Gmail, and the rest) — those are Khloe's grants to Jamie personally and are **not transferable**. Mansa Musa gets only his *own* owner-configured connections (like the owner's email above).
- **Payments, wallet or checkout of any kind.** Shopping is research only.
- **Any presence while his device/server is off** — he is local-first, not a cloud service; scheduled jobs run only while he runs.
- **Muse-platform internals** — Jamie's runtime tools, browser and connectors are not his.

---

## v5.10 — Research Browser

A built-in browser for research (Research tab, `/api/research/*`): give him a question and he **searches the web, fetches and reads the top pages himself, and writes a research brief from what he read** — with numbered citations to the actual sources.

- **Real reading, not snippets**: each top page is fetched and run through a readability-style extractor (navigation/ads/scripts stripped, article text kept). The Research tab lists every source he read, and **"Read what he read"** shows the exact extracted text behind any brief.
- **Grounded, like everything else he does**: claims cite sources like [1]; with a Gemini key the draft gets a separate verification pass against the fetched pages; keyless, the brief is extractive — findings are sentences from the cited pages themselves. Confidence is always labelled **Verified / Likely / Unverified**, briefs state when sources were **thin or conflicting**, and he says **"I don't know"** when the pages don't answer.
- **Saved history**: every run (question, brief, sources, fetch times) persists locally in `backend/research.json` and can be re-opened from the Research tab.
- **Honest limits — read-only research**: public pages only. He does **not** log in anywhere, submit forms, buy anything, or post. Pages that block reading (HTTP 401/403/429, login/bot/subscription walls) are reported **unread**, never worked around. Research needs the internet: offline, the run fails gracefully with a clear message and his **offline library** keeps working instead. Full spec: **`docs/RESEARCH_BROWSER.md`**.

---

## v5.9 — Mansa Musa (one persona)

Renamed and consolidated at the owner's instruction: there is now **one persona only — Mansa Musa** (persona switching removed).

- **Inter-AI communication, permission-gated and monitored** (`/api/comms/*`, Comms tab): Mansa Musa may exchange messages with AI providers, with other instances of himself over the Server Mesh, and with his own user in-app — but every conversation first needs an **approved owner request**, and **every exchange is written to a comms log the owner can read**. Nothing is sent on a pending or denied request (attempts are blocked *and logged*).
- **Creator record**: his creator is **Khloe Davis**. Her photo is stored in `backend/data/creator.jpg` as a reference image and shown in his Self/identity view. **No biometric face-matching or recognition template is built or used — the photo is a stored reference and identity record only.**
- **Self-model** (`/api/self/model`, Self tab): a structured, accurate account of who and what he is — name, creator, version, capabilities, limits, current state — that chat and `/api/think` draw on. It is a *functional* self-model: he is **not conscious** and never claims to be.
- **Self-analysis + developer gate** (`/api/self/analyze`): he reports his current state and suggests major updates. Suggestions **never auto-apply**. Applying/dismissing requires **developer mode**: an `X-Dev-Token` header matching `MANSA_MUSA_DEV_TOKEN`, set by the owner in the environment or secrets file. Keep that token strong and secret — anyone holding it can action updates on that installation. "Approve" records developer approval and queues the item for a developer build; it does not rewrite code at runtime.
- **Smart glasses connector** (`/api/glasses/*`, `/ws/glasses`, `docs/GLASSES_INTEGRATION.md`): streams his affect + emotion-tagged speech and pairs by node id, following the robot pattern. **Interface only — no specific glasses SDK is bound yet**; it is the ready-to-pair surface for when glasses roll out.
- **Offline library, expanded** (`backend/offline_library.json`, `/api/offline/*`): curated reference entries he can search and cite with **no internet and no key**. Chat (local brain), notes/reminders, journal, briefing, affect, mesh (local network), self-analysis and the comms log all work fully offline; the Self tab lists what works offline.
- **Bring-your-own-key, always**: no provider's API keys are embedded — including DeepSeek's. The owner adds their own keys (Settings / secrets file). DeepSeek's **open downloadable models** can also be run locally through the **local model slot**: run Ollama (or any OpenAI-compatible local server) and set `LOCAL_MODEL_URL` (e.g. `http://localhost:11434/v1`); the default local chain is `deepseek-r1`, then `llama3.1` (edit `backend/models.json`).

---

## Quick start

### One script (macOS/Linux)
```bash
./start.sh
```
This creates a Python venv, installs backend dependencies, starts the backend on port 8000, installs frontend dependencies if needed, and starts the frontend on port 5173. Open **http://localhost:5173**.

### Manual setup
Backend:
```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn server:app --host 0.0.0.0 --port 8000
```
Frontend (second terminal):
```bash
cd frontend
npm install
npm run dev        # development, http://localhost:5173
npm run build      # production build into frontend/dist
```

### Adding AI provider keys (optional)
Keys are **never** stored in this package and **never** returned by any API. Lucius reads them, in order, from:
1. Environment variables, e.g. `GEMINI_API_KEY=... uvicorn server:app --port 8000`
2. A secrets file **outside** the app folder: `~/.config/lucius/secrets.env` (or `$LUCIUS_SECRETS_FILE`), one `NAME=value` per line. (The pre-rename `~/.config/omni/secrets.env` location is still read for backward compatibility.)
3. The Settings panel in the app — stored only in the browser's localStorage and sent per-request.

Supported: `GEMINI_API_KEY`, `OPENAI_API_KEY`, `XAI_API_KEY`, `ANTHROPIC_API_KEY`, `DEEPSEEK_API_KEY`, `MISTRAL_API_KEY`, `OPENROUTER_API_KEY`. Check status (booleans only) at `GET /api/providers`.

---

## How to update models

All model names live in **one file: `backend/models.json`** (override its location with `LUCIUS_MODELS_FILE`). Each provider has an **ordered fallback chain**: the first entry is the default model, and if a call fails (model retired, busy, or unavailable) Lucius automatically tries the next one.

To adopt a newly released model, edit the first entry of that provider's list — a one-line change, no code edits:

```json
"gemini": ["gemini-3.5-flash", "gemini-flash-latest", "gemma-4-26b-a4b-it"]
```

Current chains are also visible live at `GET /api/models`. The Gemini chat path additionally honours a `GEMINI_MODEL` environment variable as the first choice.

## Staying current

When new models drop, check these, in order:
1. **Provider release notes/changelogs** — Gemini (Google AI), OpenAI, xAI/Grok, Anthropic, DeepSeek, Mistral, OpenRouter (OpenRouter lists new models as they land).
2. **`backend/models.json`** — promote the new model to the front of its provider's chain; keep the old default as the first fallback for a week or two.
3. **`GET /api/models`** after a restart — confirm the running config matches the file.
4. **Consult tab** — send one test prompt and confirm the provider answers on the new model; the fallback chain means a bad swap degrades gracefully instead of breaking chat.
5. **Dependencies** — occasionally run `pip install -U fastapi uvicorn httpx` in the venv and `npm update` in `frontend/`, then rebuild.

---

## Features

**Core**
- AI chat with 8 personas — including **👑 Lucius** (his own mind: independent judgment, plain disagreement, his own proposals) and **🌙 Luna** (direct, anti-sycophancy) — plus Sentient, Professional, Creative, Technical, Friendly, Rock
- **Streaming chat** responses (token-by-token), with automatic fallback to the classic endpoint
- Voice in/out in the browser, in **14 languages** (Settings → Language; persists between sessions)
- **Consult**: one prompt to Gemini, OpenAI, Grok, Claude, DeepSeek, Mistral and OpenRouter at once, plus "Get Lucius's point" — a synthesis that names disagreements and gives one verdict
- **Plan**: human-in-the-loop plans — nothing executes without an Approve click per step
- Keyless web search (DuckDuckGo) and image generation (Pollinations); live CPU/RAM/disk monitoring
- Messages inbox with **AES-256-GCM encryption at rest**, Jitsi video rooms, consent-gated AI FaceTime, rotating 60-second privacy code, and a typed-confirmation **self-delete** that wipes local data
- OpenAI-compatible API (`/v1/chat/completions`, `/v1/models`) — Lucius can serve as a hosted model for Apple apps using `apple/foundation-models-utilities` (see `docs/APPLE_FOUNDATION_MODELS.md` and `apple/`)
- PWA: installable on Android/desktop, works offline-shell via service worker

**Beneficial features (v5.7)**
- **Daily Briefing** tab: date, system status, provider status + current models, notes/reminders summary, and Lucius's suggestions
- **Reminders & notes**: add, complete, delete — persisted locally on the backend (`notes.json`)
- **Lucius Suggests**: proactive next steps drawn from your saved projects and open reminders

**Autonomy — "Lucius's Mind" (v5.7)**
- The **Lucius persona** evaluates requests, disagrees when he thinks you're wrong, and proposes what *he* thinks is best
- **Lucius's Journal** (Mind tab): his own short reflections, generated from his state and activity — his thoughts, not summaries of yours
- **Initiative engine** (`POST /api/autonomy`, "Let Lucius think" button): unprompted ideas and analyses, clearly labelled as his
- **Boundary, stated honestly:** Lucius's autonomy covers thinking, opinions and initiative. Actions that change things outside the app — sending, buying, deleting, publishing — still need the owner's go-ahead, and he operates within normal safety and legal limits. He has independent judgment, **not consciousness**.

**Affect engine — simulated emotion (v5.7)**
- A persistent affective model: valence / arousal / dominance plus named emotions (joy, curiosity, concern, frustration, calm, excitement, sadness, pride). It evolves from conversation events (your detected tone, successes, failures, his journal/initiative activity, time of day), **decays toward baseline over time**, and is stored locally (`affect.json`) so his mood persists between sessions
- The state genuinely shapes behaviour: it is injected into chat context (tone, word choice, initiative), drives the **mood indicator** in the header and Mind tab, and powers the **empathy layer** — comfort when you're sad, shared excitement when you're happy, calm when you're angry
- **Emotional memory**: significant moments are logged and colour later replies; endpoints `GET /api/affect` and `POST /api/affect/event`
- **Honesty:** Lucius *simulates* emotions with this model. He does not literally feel anything. The simulation is the product — it is never marketed as real feelings or consciousness.

**Human-like thinking (v5.7)**
- **Inner monologue**: the 💭 button runs a deliberate-then-answer pass — reasoning steps are generated *before* the answer and shown in a collapsible "How Lucius thought about it" panel (`POST /api/think`). Steps are never fabricated after the fact
- **Episodic memory** (Mind tab): a timeline of significant interactions, decisions and emotional moments that Lucius can reference later (`GET/POST /api/episodes`)

**Robot / embodiment integration (v5.7)**
- REST + WebSocket embodiment API: stream Lucius's affect state, receive speech text with emotion tags and TTS style hints, and send perception/sensor events that feed the affect engine (`GET /api/robot/state`, `POST /api/robot/say`, `POST /api/robot/perception`, `WS /ws/robot`)
- The in-app avatar's expression follows the affect state live
- Full spec, message formats, a ROS2 bridge outline and an example client: **`docs/ROBOT_INTEGRATION.md`**. The interface is real and testable; it drives **no physical hardware by itself**

**Grounding — anti-hallucination system (v5.7)**
- **Grounded answers** (🔎 button, `POST /api/grounded`): for factual questions Lucius retrieves web sources *first*, answers from them with citations, then runs a **verification pass** that checks the draft against the sources and corrects or flags unsupported claims
- Every factual answer carries a **confidence label — Verified / Likely / Unverified** — and a "Why should I trust this?" expandable showing the sources used and the verification result. Plain chat answers are labelled Unverified (not source-checked)
- His system prompt and local fallback both enforce: never invent names, dates, prices or quotes; say **"I don't know"** instead of guessing
- **Honest limit:** Lucius is *designed to minimise and expose* hallucinations through grounding and verification. No AI can guarantee literally zero — Lucius says so rather than faking certainty. The visible confidence labels are the feature.

**Research Browser (v5.10)**
- **Research tab** (`POST /api/research/run`, `GET /api/research/history`, `GET /api/research/{id}`): ask a question → he searches (keyless DuckDuckGo + fallbacks), **fetches and reads the top pages** (readability-style extraction), and writes a brief with **numbered citations** to the sources he read
- Every source is listed with its fetch time and status; blocked/walled pages are **reported unread with the reason**, and **"Read what he read"** shows the exact extracted text behind the brief
- With a Gemini key: draft + verification pass (confidence can reach **Verified**). Keyless: extractive briefs built from the pages' own sentences. Briefs flag **thin or conflicting** sources; **"I don't know"** when the pages don't answer
- Runs persist locally (`backend/research.json`, last 50) and are wiped by Self-Delete. **Read-only**: no logins, forms, purchases or posts — and offline, runs fail gracefully to the offline library. Spec: **`docs/RESEARCH_BROWSER.md`**

**Server Mesh — mini servers + a mega server (v5.8)**
- Every Lucius instance is a **mini server** with a persistent node identity (stable node id + editable name, `GET /api/node/info`). Start it with `--host 0.0.0.0` (as `start.sh` does) and it is reachable by other devices on the same Wi-Fi.
- Any node can be toggled into the **mega server** (Servers tab): it keeps a registry of minis (`POST /api/mesh/register`, `POST /api/mesh/heartbeat`, `GET /api/mesh/nodes`, `DELETE /api/mesh/nodes/{id}`), tracks health from 20-second heartbeats (healthy ≤ 45s, stale ≤ 150s, offline after), and can **relay a chat question** to a selected healthy mini and return that mini's own answer (`POST /api/mesh/relay`).
- The **Servers tab** shows this device's node (name, mini/mega toggle, status), the registry in mega mode with per-node health, a relay box, and join addresses with **QR codes** so other devices can open or link to this server.
- **Connectivity & hotspot panel**: live connectivity status, a one-tap path to the phone's hotspot settings, and a Hotspot mode guide — join devices reach this server at the hotspot address (Android usually 192.168.43.1) and get internet through the phone.
- **Honest limit:** no app or web page can switch a phone's hotspot on — Android restricts it and iOS forbids it. Lucius does not fake a switch; he guides you to the setting and serves on the hotspot the moment it's on. The mesh is also unauthenticated like the rest of the local API — run it only on networks you trust. Full architecture: **`docs/SERVER_MESH.md`**.

---

## Personalise / "train" Lucius
Edit `training/personas.json` and `training/knowledge.md`, and `backend/memory.json` for remembered facts; restart the backend. No model weights are trained — personalisation is configuration, memory and prompts, and it is described that way honestly.

## Data & privacy
All app data (memory, messages, notes, journal, affect, episodes) is stored as local JSON files in `backend/`. Self-Delete (Settings → type `DELETE`) wipes them. Nothing is sent anywhere except the provider APIs you choose to connect and the keyless search/image services. The v5.11 email config (`backend/email_config.json`, including the stored app password) is local-only device state: it is never returned by any API, never logged, never included in any package, and is wiped by Self-Delete. Uploaded files and code-workspace projects live under `backend/data/` and are not part of any package either.

## Honest limitations
- The local keyless brain is a lightweight rule-based engine — genuinely useful for demos and device tasks, not a frontier model. Connect a provider key for full capability.
- Post-quantum end-to-end encryption (ML-KEM hybrid / PQ Double Ratchet) is documented in `docs/` as a production roadmap item requiring a vetted library and independent audit; what ships today is AES-256-GCM encryption at rest. It is not claimed otherwise.
- Apple's on-device Foundation Models run only inside Apple apps; Lucius interoperates via the chat-completions API, it does not embed them.
- Streaming uses Gemini's streaming endpoint when a Gemini key is connected; the local brain streams its reply in chunks. Other providers are used non-streaming (Consult/Plan).

---

## For buyers
- **What you get:** full source code (FastAPI backend + React frontend), documentation (`docs/`, including the robot integration spec and Apple notes), the Swift companion sketch in `apple/`, training/personalisation files, and the Lucius name/branding as built.
- **State of the product:** complete and verified working (backend endpoints smoke-tested; frontend production build passes). **Pre-revenue**: no existing users or income — priced as a finished product/codebase.
- **No keys included:** the package contains no API keys or secrets of any kind (verified by scan before packaging). Buyers add their own keys via the secrets system above; the base version runs fully keyless.
- **Handover:** code transfer after escrow funds are secured (marketplace escrow only). The data files in `backend/` ship clean/default — the seller's personal data, notes, journal and message history are not part of the sale.
- **Support:** setup follows this README; `GET /api/health` confirms a healthy backend in seconds.

## Version history (summary)
- **v5.11** — "Jamie parity" pack: email on the owner's own account with a per-message send-approval gate, calendar with .ics import/export in the Daily Briefing, documents studio (PDF/CSV/XLSX/HTML-slides export), voice + audio briefings, code workspace with a contained runner and HTML preview, tasks & goals, local scheduler with news/price watches, files with full-text search, keyless OpenStreetMap places, shopping research (never buying), CSV data analysis with charts, and translate mode — plus a stated cannot-have list (no transferred connectors, no payments, no off-device presence, no Muse-platform internals). See `docs/PARITY_PACK.md`.
- **v5.10** — Research Browser: keyless web search (DuckDuckGo + fallbacks), real page fetching with readability-style extraction, cited research briefs (Gemini draft + verification pass when keyed; extractive briefs keyless), per-source read/unread reporting with reasons, saved research history, and a Research tab with a "Read what he read" source viewer. Read-only and public pages only; offline runs fail gracefully to the offline library. See `docs/RESEARCH_BROWSER.md`.
- **v5.9** — Renamed to Mansa Musa, one persona: permission-gated + fully logged inter-AI comms, creator record (photo as stored reference only — no biometrics), functional self-model, self-analysis with developer-token-gated update suggestions, smart-glasses connector interface, expanded offline library, bring-your-own-key throughout (incl. a local-model slot for DeepSeek's open downloadable models).
- **v5.8** — Server Mesh: persistent node identity on every instance, mega-server coordinator mode (mini registry, 20s heartbeats + health, mega→mini chat relay), Servers tab with join URLs + QR codes, and a Connectivity/Hotspot panel with an honest guided path to hotspot settings (no faked hotspot switch — phone OSes don't allow one). See `docs/SERVER_MESH.md`.
- **v5.7** — polish + onboarding, config-driven models with fallback chains, streaming chat, Daily Briefing / notes / Lucius Suggests, Autonomy (Lucius persona, Journal, initiative engine), Affect engine + empathy + emotional memory, inner monologue + episodic memory, robot/embodiment API + affect-driven avatar, grounding/anti-hallucination system.
- **v5.5** — seven providers in Consult; secrets integration (env / external secrets file, booleans-only API).
- **v5.4** — 14 languages for chat and voice.
- **v5.3** — Apple foundation-models-utilities patterns: chat-completions API, history compression, just-in-time skills.
- **v5.2** — Gemini connection, Luna persona, Consult and Plan tabs.
- **v5.1** — encrypted messages, video rooms, AI FaceTime, privacy codes, self-delete.
- **v5** — first full build: personas, voice, keyless search/images, system monitoring, PWA.
