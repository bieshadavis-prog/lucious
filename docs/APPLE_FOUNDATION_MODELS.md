# Apple foundation-models-utilities — how it is added to LUCIUS
Source: https://github.com/apple/foundation-models-utilities (Apple, Apache-2.0)
"Emerging and experimental patterns for building with the Foundation Models framework."

## What was integrated (v5.3)
1. **ChatCompletionsLanguageModel compatibility** — that client talks to any server using the
   chat-completions REST API. LUCIUS now exposes `POST /v1/chat/completions` and `GET /v1/models`,
   so an Apple app using Apple's package can use LUCIUS as its hosted model (Gemini-backed when a
   key is set, otherwise LUCIUS's local brain). This also makes LUCIUS compatible with the wider
   chat-completions ecosystem.
2. **History Management patterns** — `POST /api/history/compress` applies the package's composed
   strategies in order: dropping completed tool calls → rolling window (default 10 entries) →
   summarizing history into a single entry when the window still exceeds the token threshold.
3. **Skills pattern** — `GET /api/skills`: just-in-time skill instructions (music-studio,
   foundation, video-chat-business, honest-review) that activate only when a message matches,
   keeping the base context clean — the same idea as the package's `Skills`/`SkillActivations`.

## The honest platform limit
Apple's Foundation Models themselves run on-device inside Apple apps (Apple platforms; the
package also supports select Linux for its utilities). They cannot run inside LUCIUS's web/Android
PWA or its Linux FastAPI server. The Swift companion in `apple/` (Package.swift +
LUCIUSAppleBridge.swift) is the real route: build that in Xcode and it connects to LUCIUS over /v1.
