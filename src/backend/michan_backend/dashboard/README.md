# Dashboard

Immutable provisioning, trusted telemetry ingestion, latest quantity state and stable signed history pagination. HTTP reads require Home User/Admin sessions and share the read budget.

The schema is `0002_dashboard`. Confirmed observations are ordered by source revision; telemetry does not establish device state or connection liveness. History tokens bind the catalog, subject, filter, ordering key and revision fence.

Contract review and hardware acceptance remain pending. Tests were not executed while splitting commits.
