# Lucius Server Mesh (v5.8)

Khloe's request, in her words: *"mini servers and a mega server that basically manages the mini servers for the devices thing"* — plus a hotspot mode so a phone can keep its server on the internet. This document describes what was actually built, how to use it, and — plainly — the one part no app can do.

---

## Architecture

**Every Lucius instance is a mini server.** On first boot the backend creates a persistent node identity (`backend/node.json`): a stable `node_id`, an editable display name, and a role. The identity survives restarts, so a device is recognised as the same server every time. Wipe it (and the registry) any time with the typed-confirmation self-delete in Settings.

**Any node can be toggled into the mega server** (Servers tab → Role → Mega server). The mega is the coordinator:

- It keeps a **registry** of mini servers (`backend/mesh.json`): node id, name, reachable address, version, first-seen and last-seen times.
- Minis **register** with the mega and then **heartbeat every 20 seconds**. Health is derived from the last heartbeat: **healthy** ≤ 45s, **stale** ≤ 150s, **offline** after that.
- The mega can **relay a chat question** to a selected healthy mini: it forwards the message to that mini's own `/api/chat` and returns the mini's answer, labelled with which node answered. Offline nodes are refused with an explanation rather than silently retried.
- A mega also registers *itself* in its own registry, so the Servers tab shows the whole mesh in one list.

There is no cloud component and no account. The mesh lives entirely on the local network.

### Endpoints

| Endpoint | What it does |
|---|---|
| `GET /api/node/info` | This device's node id, name, role, version, LAN addresses, API URLs, uptime |
| `POST /api/node/name` | Rename this node (`{"name": "…"}`) |
| `POST /api/node/role` | Toggle role (`{"role": "mini"}` or `{"role": "mega"}`) |
| `POST /api/node/mega` | Set/clear the mega-server API address this mini heartbeats to (`{"mega_url": "http://192.168.1.10:8000"}`) |
| `POST /api/mesh/register` | A mini registers with a mega (also used as the automatic heartbeat — it refreshes `last_seen` and heals dropped registrations) |
| `POST /api/mesh/heartbeat` | Heartbeat-only update; unknown nodes are auto-registered |
| `GET /api/mesh/nodes` | The registry with per-node health and heartbeat age |
| `DELETE /api/mesh/nodes/{id}` | Remove a node from the registry (a still-linked mini will re-register on its next heartbeat — unlink it on the mini itself to remove it for good) |
| `POST /api/mesh/relay` | Mega → mini chat relay (`{"node_id": "…", "message": "…"}`) |

### Reaching the server on the local network

The backend must listen on all interfaces — `start.sh` already starts it with `--host 0.0.0.0`. If you start it by hand, use:

```bash
uvicorn server:app --host 0.0.0.0 --port 8000
```

Ports: the API listens on **8000** (`LUCIUS_PORT` to change), the app UI on **5173** (`LUCIUS_APP_PORT` to change; the Servers tab builds join addresses from the port you actually opened the app on). Allow those ports through the device firewall if other devices can't connect.

### Security note (honest)

The mesh endpoints are **unauthenticated**, like the rest of Lucius's local API. Anyone on the same Wi-Fi/hotspot who knows the address could register a node or read the registry. Only run a mesh on networks you trust (your home Wi-Fi, your own phone hotspot). Do not port-forward a Lucius server to the public internet.

---

## How devices join

### Path 1 — same Wi-Fi (LAN)

1. Start Lucius on each device (`./start.sh` — backend binds `0.0.0.0`, so it is reachable on the LAN).
2. Pick one device to be the mega: Servers tab → Role → **Mega server**. Note its **API address** shown in "Let other devices join" (e.g. `http://192.168.1.10:8000`).
3. On each other device: Servers tab → "Link this mini to a mega server" → paste the mega's API address → Save.
4. Within ~20 seconds the mini appears in the mega's registry as **healthy**. The mega can now relay questions to it.
5. People can also just *use* a mini directly: on any device on the same Wi-Fi, open the app address shown with the QR code in that mini's Servers tab (e.g. `http://192.168.1.11:5173`) — no Lucius install needed on the browsing device.

### Path 2 — phone hotspot

Use this when there is no Wi-Fi router, or when the phone should be the thing keeping everything connected:

1. Connect the phone to the internet (Wi-Fi or mobile data).
2. Turn the phone's hotspot **on** (see the limitation below — you do this in the phone's settings; the Servers tab's Connectivity panel opens that screen for you on Android and gives exact steps on iPhone).
3. On each other device, join the phone's hotspot Wi-Fi like any other network.
4. Devices open the Lucius app at the **hotspot address** shown in the phone's Servers tab (with QR code). Android phones usually give themselves **192.168.43.1** on their own hotspot; iPhones usually use **172.20.10.1**. If the phone is also the mega, minis link to its API at that same address on port 8000.
5. Internet for the joined devices flows through the phone (its Wi-Fi/mobile data), so the mini server on the phone stays reachable *and* online for them.

---

## The hotspot limitation — stated plainly

**No app or web page can switch a phone's hotspot on or off.** Android restricts hotspot control to system/carrier-privileged apps, and iOS forbids it entirely; a web app (including this PWA) has no API for it at all. Lucius therefore does **not** fake a hotspot switch.

What Lucius does instead, in the Servers tab → **Connectivity & phone hotspot** panel:

- Shows live connectivity status (browser online/offline, backend reachable).
- A prominent **"Open hotspot settings"** button: on Android it deep-links to the tethering settings screen (`android.settings.TETHER_SETTINGS` intent) as far as the platform allows; on iPhone — where no such link exists — it shows the exact taps (Settings → Personal Hotspot → "Allow Others to Join").
- A **Hotspot mode guide**: the four steps above, plus this device's hotspot address and a QR code for it, so joined devices can open Lucius immediately once the hotspot is on.

The server side needs no special "hotspot mode": because the backend binds `0.0.0.0`, it is already listening on the hotspot interface the moment the hotspot exists.

---

## Files

- `backend/node.json` — this device's node identity (created on first boot; safe to delete to reset identity).
- `backend/mesh.json` — the mega registry (only meaningful on a node that acts as mega).
- Frontend: the **Servers** tab in `frontend/src/App.jsx` (this device, join addresses + QR, registry, relay, connectivity/hotspot panel).
