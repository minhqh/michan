# Historical HTTP candidates and Gateway drafts

For frontend HTTP integration, use **[../openapi.json](../openapi.json)**: published version **1.1.0**, all **20 operations**. Read the [frontend API / WebSocket guide](../frontend-api-guide.md) and [local handoff and mock mapping](../../../../docs/BACKEND_FE_INTEGRATION_HANDOFF.md).

The core HTTP candidate `0.7.1-core-draft` is **SUPERSEDED** by the published artifact. Its schemas and examples remain as historical evidence. The 15-operation command candidate is also a historical review/regression artifact, not a current integration source. The former 12-operation baseline is available in Git at `b0879a72b815d4c404f6c8377c424637ddefef57`.

Gateway schemas/examples in this directory remain drafts for review and scripted peers; the HTTP publication does not promote Gateway or AI contracts. FE/HW/AI review and external integration acceptance remain pending independently of HTTP publication. Tests of current HTTP responses load `contracts/openapi.json`; explicitly historical compatibility tests may still read older candidates.

- [commands/examples.json](commands/examples.json)
- [commands/gateway-wire-v2.schema.json](commands/gateway-wire-v2.schema.json)
- [commands/openapi.commands.draft.json](commands/openapi.commands.draft.json)
- [core/gateway-wire-v3.schema.json](core/gateway-wire-v3.schema.json)
- [core/openapi.core.draft.json](core/openapi.core.draft.json)
- [gateway/examples.json](gateway/examples.json)
- [gateway/gateway-wire.schema.json](gateway/gateway-wire.schema.json)
