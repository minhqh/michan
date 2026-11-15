# Device commands

Idempotent manual command admission, bounded dispatch, permanent evidence, uncertain-result recovery, per-device override and independent LED safety state.

GET command status requires owner/Admin; command history requires Admin. Gateway v2 is explicit and commands never replay physical execution after ambiguous transport. Schema0003 includes durable identities, dispatch markers, evidence and control state.

Candidate contracts remain drafts. Hardware acceptance and tests of this reconstructed checkpoint are pending.
