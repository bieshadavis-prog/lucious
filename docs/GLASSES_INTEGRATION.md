# Smart Glasses Integration — Mansa Musa v5.9

## Honest scope — read this first

**No specific smart-glasses SDK is bound yet, and no glasses hardware is
controlled by this code.** There is no shipping glasses product paired with
Mansa Musa today. What v5.9 provides is the **ready-to-pair interface** —
the same pattern as the robot/embodiment API (`docs/ROBOT_INTEGRATION.md`) —
so that when glasses hardware rolls out, a thin client on the glasses only
has to speak this protocol. Anyone claiming a particular pair of glasses
already "works with Mansa Musa" out of the box is overstating it.

## What the interface does

A glasses client connects to a running Mansa Musa node and receives:

- His **simulated affect state** (valence / arousal / dominance + named
  emotions) and the matching facial **expression** name/emoji.
- **Emotion-tagged speech**: text he wants spoken, tagged with the dominant
  emotion and TTS style hints (rate/pitch), for the glasses' speaker or a
  paired phone to render.
- A minimal **HUD payload** (`hud.line1`, `hud.line2`) sized for a small
  heads-up display.

The client can send back **perception events** (e.g. "user looked at a
reminder", "noisy environment") which are applied to the affect model.

## Pairing

Pairing is **by node id**: every Mansa Musa node has a persistent
`node_id` (see `GET /api/node/info`). The glasses client:

1. Finds the node on the local network (same Wi-Fi or phone hotspot as the
   mesh — see `docs/SERVER_MESH.md`).
2. Opens the WebSocket (or polls REST) at that node's address.
3. Optionally sends `{"type":"pair","name":"<glasses name>"}` as its first
   WebSocket message.

Like the rest of Mansa Musa's local API, this surface is **unauthenticated**
— use it only on trusted networks.

## REST endpoints

| Endpoint | Purpose |
|---|---|
| `GET /api/glasses/state` | Full state packet: pairing info, affect, expression, last speech, HUD lines, TTS style |
| `POST /api/glasses/say` | Body `{"text": "..."}` — sets the current emotion-tagged speech for glasses to render |
| `POST /api/glasses/event` | Body `{"kind": "sensor", "detail": "...", "deltas": {...}}` — perception event applied to the affect model |

## WebSocket

`WS /ws/glasses` — on connect, and roughly every 5 seconds, the server
pushes the full state packet. The client may send:

```json
{"type": "pair",  "name": "Khloe's glasses"}
{"type": "say",   "text": "Reminder: studio call at three."}
{"type": "event", "kind": "sensor", "detail": "user glanced at HUD"}
```

## When real hardware is chosen

Binding a real SDK later means writing one small client that translates
this protocol to the glasses' native API (display + audio). No server
changes should be needed. That future binding is also one of Mansa Musa's
own self-analysis suggestions (`/api/self/analyze`) — and, like all major
updates, it can only be actioned with the developer token.
