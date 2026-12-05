# Lucius v6.0 — Merge Notes

What was merged into Lucius v6.0, from where, and what is honestly limited.
Sources: **(A)** the `Omni.sentient` GitHub repo (Emergent-built OMNI v4/v5, PRD in that repo),
**(B)** the owner's "Omnova — Personal AI Mainframe" spec, **(C)** Lucius v5.11 as it already existed.

## A) From the Omni.sentient repo

| Repo feature | Status in v6.0 |
|---|---|
| Personas Genius 🧠, Coder 💻, Coach 💪, Zen 🧘 (+ Creative 🎨) | ✅ Added to the persona set (backend `PERSONAS` + `training/personas.json` + sidebar picker) |
| 10 achievements (First Contact, Night Owl, Early Bird, Code Master, Curious Mind, Polyglot, Note Taker, On Fire, Unstoppable, Power User) | ✅ Implemented server-side in `/api/achievements`, driven by a persistent stats store (`backend/data/stats.json`); shown in the left sidebar |
| Daily chat streak tracking | ✅ `streak`/`last_chat_date` in `/api/stats`; consecutive-day logic; feeds On Fire / Unstoppable |
| Daily tips | ✅ `GET /api/daily-tip` (rotates by day of year), shown at the top of the chat |
| Follow-up suggestions after each response | ✅ Every `/api/chat` reply carries `suggestions` (3, rule-based); streaming chat fetches them from `POST /api/suggestions`; rendered as chips |
| `[[NOTE: content]]` notes syntax | ✅ Parsed in both `/api/chat` and `/api/chat/stream`; saves through the existing notes system and counts toward Note Taker |
| Sessions history | ✅ `GET /api/sessions` (a session = a burst of chatting, 30-min gap or new day starts a new one); last 5 shown in the sidebar |
| Dark/light theme toggle | ✅ Settings → Customize (persisted; light theme is a CSS override set) |
| Notes system, mood detection, voice I/O, DuckDuckGo search, Python code execution, sliding sidebars/settings, real-time CPU stats | Already in Lucius (notes/reminders, affect engine, Web Speech voice, keyless DDG search, Code workspace runner, sliding panels, `/api/system`) — kept as-is |

## B) From the Omnova spec (applied to Lucius; name stays LUCIUS)

| Spec item | Status in v6.0 |
|---|---|
| Model router Gemini → OpenAI → fallback, friendly failure, never a raw error | ✅ `_route_chat` in the backend; replies carry an `engine` label; on provider failure the local brain answers with a plain-language note |
| Status light (green/amber/red + reason) | ✅ `GET /api/brain-status`; header dot + label, polled every 30 s (red when the backend itself is unreachable) |
| Memory that sticks per user | ✅ Server-side per-account profile + habits in `backend/data/users.json`; owner memory unchanged |
| Accounts: username + personal PIN | ✅ `/api/accounts/signup` + `/api/accounts/login`; PBKDF2-HMAC-SHA256 PIN hashes with per-user salt; login/signup gate screen; "continue as owner" keeps the old single-user flow |
| Developer door | ✅ **Replaced by a Developer Panel with NO verification at all** — the owner ordered the panel's PIN removed, then its identity verification removed entirely. The panel (Developer tab) opens directly: provider key status (booleans only), user list, API keys, connector status, kill-switches. There is no PIN, no code word, and no lockout anywhere in this build |
| Customization: layouts, panels, theme, sliders, custom instructions, habit learning, voice picker, avatar | ✅ Settings → Customize; persisted in localStorage and (when logged in) to the server profile. Layout presets Focus/Dashboard/Compact; panel toggles for hardware monitor, memory, achievements; accent colour via CSS variable; font S/M/L; sliders + custom instructions folded into the chat system prompt; habit learning = word/topic frequency counter; avatar = stylized SVG face (skin tone / hair / eye colour) shown in Settings and FaceTime |
| Voice Mode with barge-in + continuous mode | ✅ Mic tap / speech result cancels `speechSynthesis` immediately; continuous toggle re-listens after each reply |
| SMS connector (Twilio) with "Connect later" + simulator | ✅ Webhook `POST /api/connectors/sms/webhook` (Twilio form fields → TwiML reply), config storage, on/off toggle, `POST /api/connectors/simulate`, last-50 log. Real texts need the owner's Twilio account — not connected |
| Messenger connector with verify token + simulator | ✅ `GET/POST /api/connectors/messenger/webhook` (hub verification against the stored token; POST composes + logs replies), same config/toggle/simulate/log pattern. Actual delivery needs a connected Meta Page token |
| Snapchat | ⏭️ Skipped, as the spec says (no public chatbot API) |
| Omnova-to-Omnova messaging by username, `@lucius` in threads | ✅ `GET /api/people/search` over accounts; a message containing `@lucius` appends a Lucius reply to the thread (existing AES-256-GCM at-rest encryption kept) |
| Omnova's own API with issuable/revocable keys | ✅ `/api/apikeys` issue (full key shown once, SHA-256 hash stored), list (prefix + usage only), revoke. `/v1/chat/completions` requires a valid Bearer key **while any active key exists** and counts usage; with no active keys it stays open for local use |
| Internet toggle + offline readiness | ✅ Header 🌐 switch sent with chat; off ⇒ no web path, answers from memory + saved knowledge, labelled in the reply metadata |
| Saved knowledge (non-executable files only) | ✅ `POST /api/knowledge/upload` accepts **.txt/.md/.pdf only** (everything else → HTTP 400), stored in `backend/data/knowledge/`; keyword-matched snippets are included in chat, especially with the internet off. PDF text extraction uses `pypdf` when installed; otherwise the PDF is stored and labelled "not read" — never faked |
| Kept from OMNI: hardware monitor, personas, achievements, image generation, Android PWA | ✅ All kept and re-verified |

## C) Kept from Lucius v5.11 (unchanged, regression-checked)

Affect (simulated emotion) engine, grounded answers with confidence labels, research browser, Consult (multi-model) + Plan, Journal/episodes/inner-monologue, Daily Briefing, server mesh (mini/mega + relay), robot + smart-glasses interfaces, permission-gated AI-to-AI comms, owner email (approval-gated sending), calendar/.ics, documents studio with PDF/XLSX/slide export, code workspace, goals, scheduler/watches, files, places, CSV analysis, translate, audio briefings, 14 languages, rotating privacy code, self-delete (now also wipes the v6.0 data files), Apple `/v1` chat-completions compatibility, offline library.

One pre-existing gate is **not** part of the Developer Panel and was left as-is: applying *self-update suggestions* in the Self tab requires the owner's `MANSA_MUSA_DEV_TOKEN` environment token (a v5.9 safety gate on Lucius changing his own code suggestions — unrelated to the Omnova developer door, which no longer exists).

## Honest limits

- **No real SMS/Messenger traffic yet**: both connectors are wired and simulated end-to-end, but sending to real phones/Messenger needs the owner's own Twilio account / Meta app + Page token (and Meta App Review for public Messenger use). Nothing is sent anywhere until those exist.
- **Router depth**: chat routing is Gemini → OpenAI → local. The other providers (Grok, Claude, DeepSeek, Mistral, OpenRouter, Ollama) remain available through Consult, as before.
- **Accounts are local-grade**: username + hashed PIN on one installation, no password reset, no email verification, no sessions/tokens — suitable for a personal/local deployment, not a public multi-tenant service.
- **Habit learning is simple**: a frequency counter over words/topics, not deep behavioural modelling.
- **Suggestions are rule-based**, generated locally from the message topic — no extra model call.
- **PDF knowledge** depends on `pypdf` (now in `requirements.txt`); without it, PDFs are stored but not read, and say so.
- **Light theme** is a CSS override layer over the dark-first design; a few deep panels may still read dark.
- **The Developer Panel has no access control by design** (owner's order). Anyone who can open the app on a trusted network can open it — deploy accordingly.

## v6.1 change (2026-12-04)
Personas reduced to ONE at the owner's request: Lucius himself. All other selectable personas (Genius, Creative, Coder, Coach, Zen, Luna, Professional, Technical, Friendly, Rock, Sentient, Mansa Musa) were removed from the backend, frontend and training config; unknown persona keys fall back to Lucius. The Polyglot achievement (use 3 personas) was removed since it is no longer achievable; the other 9 repo achievements remain.
