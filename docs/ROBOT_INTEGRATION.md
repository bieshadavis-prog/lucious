# Lucius Robot / Embodiment Integration

Lucius ships a **hardware-agnostic embodiment API**: any robot, avatar, or TTS client can connect to Lucius's brain and affect engine over REST + WebSocket. The interface is real and testable today (the in-app avatar uses the same affect feed). **It drives no physical hardware by itself** — motion, safety limits, and device control are the responsibility of the client/bridge you connect.

## Connection flow
1. Start the Lucius backend (`uvicorn server:app --port 8000`).
2. Poll `GET /api/robot/state` **or** open `WS /ws/robot` for a live stream.
3. To make Lucius "speak" through your embodiment, `POST /api/robot/say` with the text — you receive the text back with his current **emotion tag, expression, and TTS style hints** (rate/pitch derived from arousal/valence). Render it with your TTS and face/servo stack.
4. Feed the world back: `POST /api/robot/perception` (or a `perception` message on the WebSocket) with sensor events — these feed the **affect engine**, so what the robot perceives changes Lucius's simulated mood, which changes his expression and tone. The loop is closed: perception → affect → expression/speech.
5. Chat and thinking remain available over the normal API (`/api/chat`, `/api/chat/stream`, `/api/think`) — the embodiment layer is presentation + perception, not a separate brain.

## REST endpoints

### `GET /api/robot/state`
```json
{
  "type": "affect",
  "affect": {"valence": 0.15, "arousal": 0.35, "dominance": 0.55,
             "emotions": {"joy": 0.25, "curiosity": 0.55, "concern": 0.15, "frustration": 0.05,
                          "calm": 0.6, "excitement": 0.2, "sadness": 0.05, "pride": 0.2},
             "dominant": "curiosity", "log": []},
  "expression": {"name": "curious", "emoji": "🤔"},
  "speech": null,
  "tts_style": {"emotion": "curiosity", "rate": 1.0, "pitch": 0.93}
}
```

### `POST /api/robot/say`
Request: `{"text": "Hello, I am Lucius."}`
Response: `{"speech": {"text": "...", "emotion": "<dominant>", "expression": {"name": "...", "emoji": "..."}}, "tts_style": {...}, "note": "..."}`

### `POST /api/robot/perception`
Request: `{"kind": "user_sad", "detail": "camera: person crying", "deltas": {"concern": 0.2}}`
- `kind`: any affect event kind (`user_happy`, `user_sad`, `user_angry`, `user_anxious`, `task_success`, `task_failure`, `sensor`, …) or a custom string.
- `deltas`: optional direct adjustments to named emotions or `valence`/`arousal`/`dominance` (-1..1 scale, clamped server-side).
Response: the updated affect state.

### `GET /api/affect` / `POST /api/affect/event`
The same affect state and event intake without the robot framing — used by the web UI's mood indicator.

## WebSocket: `WS /ws/robot`
- On connect, the server immediately sends one **affect packet** (same shape as `GET /api/robot/state`).
- The server re-sends a fresh packet roughly every 5 seconds and after every message it processes.
- Client → server messages:
  - `{"type": "perception", "kind": "user_happy", "detail": "face detected smiling", "deltas": {"joy": 0.1}}`
  - `{"type": "say", "text": "Good morning."}` — sets the current speech packet (text + Lucius's current emotion/expression) that subsequent packets carry.
  - `{"type": "ping"}` — simply triggers a fresh packet.

## Expression mapping
| Dominant emotion | Expression | Emoji |
|---|---|---|
| joy | smile | 😊 |
| curiosity | curious | 🤔 |
| concern | concerned | 🥺 |
| frustration | frustrated | 😤 |
| calm | calm | 😌 |
| excitement | excited | 🤩 |
| sadness | sad | 😔 |
| pride | proud | 😎 |

Map these to your hardware however fits: LED faces, servo poses, avatar blendshapes, or a screen face (the bundled web avatar uses the emoji + a pulse animation whose energy follows arousal).

## ROS2 bridge outline
A minimal bridge is a single ROS2 node (Python, `rclpy`) that:
1. Subscribes to your perception topics (e.g. `/camera/faces`, `/audio/vad`, custom sensor topics) and translates detections into `POST /api/robot/perception` calls (or one persistent WebSocket).
2. Polls/subscribes to Lucius's affect packets and publishes them on a `/lucius/affect` topic (`std_msgs/String` JSON is enough to start; define a custom message later if you need typing).
3. Subscribes to a `/lucius/say` topic in your stack (or polls `speech` in the state packet) and forwards `text + tts_style` to your TTS node (e.g. Piper, espeak-ng, or a cloud TTS), and the `expression` to your face/servo node.
4. Keeps **all motion and safety logic on the ROS side** — Lucius supplies cognition, affect and speech content only; he never commands actuators through this API.

## Example client (Python, ~20 lines)
```python
import json, time, urllib.request

BASE = "http://localhost:8000"

def post(path, payload):
    req = urllib.request.Request(BASE + path, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req).read())

# 1. See how Lucius feels right now
state = json.loads(urllib.request.urlopen(BASE + "/api/robot/state").read())
print("Mood:", state["affect"]["dominant"], state["expression"])

# 2. The robot perceives a sad user -> Lucius's simulated concern rises
print(post("/api/robot/perception", {"kind": "user_sad", "detail": "mic: user crying"}))

# 3. Get emotion-tagged speech for the TTS/face stack to render
print(post("/api/robot/say", {"text": "I'm here. Take your time."}))
```

## Honesty notes
- Lucius's emotions are **simulated** by an affective model; the tags describe the simulation's state, not feelings.
- This API is an **interface**: it has been tested with HTTP/WebSocket clients and the bundled avatar. No robot hardware is included, certified, or claimed.
- Keep a human in control of any physical system: Lucius's autonomy covers thinking and suggestions, not actuation.
