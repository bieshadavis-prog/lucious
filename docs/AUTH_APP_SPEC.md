# Kaistros Lucius — Authorization App Specification

## Purpose
A separate, lightweight application whose only job is to deliver and refresh the user’s rotating privacy code.

## Flow
1. User authenticates once to the Auth Service (server creates the unique individual authorization identity).
2. Auth App receives short-lived privacy codes.
3. Main Kaistros Lucius app requires a currently valid privacy code + competent-adult permission before releasing or using protected personal information.
4. Codes rotate on a schedule or on demand; old codes become invalid.

## Principles
- Minimal surface area (no full companion features)
- Codes change regularly
- Server is the sole issuer
- User can revoke or force-rotate at any time

## Platform
- Mobile-first (or simple web)
- Works alongside the main companion app

## Note
This is a design specification only. No production auth server is deployed from this document.
