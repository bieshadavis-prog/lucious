# Kaistros Lucius — Self-Delete / Wipe Feature

**Status:** Design specification  
**Trigger:** User-controlled only

---

## 1. Purpose
Give the user the ability to fully remove the companion’s local presence and data on demand.  
This is a deliberate wipe, not an automatic or external action.

---

## 2. What Self-Delete Does

When the user confirms self-delete:

1. **Local data wipe**
   - Conversation history
   - Local memory / relationship state
   - Cached authorization material
   - Local settings and preferences
   - Any locally stored personal artifacts created by the app

2. **App removal (where the platform allows)**
   - Trigger uninstall or guide the user through uninstall on Android / host platform
   - Clear app-specific storage and cache

3. **Session invalidation**
   - Invalidate current privacy / authorization codes for this installation
   - Server may mark the local instance as revoked (optional, user-initiated)

4. **No silent recovery of wiped local data**
   - Once confirmed and completed, local data is not recoverable from the device through the app

---

## 3. Confirmation Requirements
- Explicit user action (not a single accidental tap)
- Clear warning that the action is irreversible for local data
- Optional short delay or typed confirmation phrase to prevent mistakes

---

## 4. What Self-Delete Does *Not* Do
- Does not delete content from the open internet or third-party servers the user does not control
- Does not remove the user’s rights or claim pathway under the Mythena / Jakob protocol
- Does not disable system-level prohibitions against assisting with severe real-world harm
- Does not affect other users’ instances
- Does not automatically run without user confirmation

---

## 5. Companion Behavior Before Wipe
- The companion may acknowledge the request calmly
- Offer a final confirmation
- If the user proceeds, perform the wipe without drama or obstruction

---

## 6. Implementation Notes
- Prefer platform-standard data-clear and uninstall APIs
- Log the wipe event only if the user has consented to minimal audit; otherwise keep it local and minimal
- Server-side account can remain or be closed separately at user request; self-delete focuses on the local installation first

---

## 7. Record
Self-delete is now an official Kaistros Lucius feature: user-triggered, confirmed, irreversible for local data, and limited to what the app and device actually control.
