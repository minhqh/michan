# Voice text commands

POST `/api/v1/voice-commands` accepts authenticated text, invokes the configured NLP HTTP adapter with a bounded timeout and uses explicit rule fallback when unavailable. A durable request ledger prevents concurrent or restarted requests from repeating command admission.

Environment queries read current dashboard state. Device actions use common command admission. Gateway v3 producer transport and alarm integration follow in the next checkpoint.
