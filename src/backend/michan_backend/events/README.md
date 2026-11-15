# Frontend resource events

Authenticated WebSocket `/api/v1/events` streams bounded best-effort invalidations after database commit. Session revocation, owner filtering, subscription changes and overflow close/resync are enforced. HTTP reads remain authoritative.

Only already-implemented resources emit updates in this checkpoint. Voice, suggestion and alert producers follow later.
