# Gateway v1 transport

Single-Gateway authenticated WebSocket sessions with bounded off-loop work, heartbeat authority, settings synchronization and telemetry ingestion. A durable developer simulator exercises replay and restart scenarios.

Only `michan.gateway.v1` is negotiated. Command/v2 and alarm/v3 support follow later. Hardware acceptance and contract review remain pending. Tests were not run while splitting commits.
