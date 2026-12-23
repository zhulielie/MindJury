### Verdict: **6.5 / 10 — Migrate Now via Managed Postgres + Short Maintenance Window**

I will take the contrarian position: **migrating now on a managed PostgreSQL instance is cheaper than maintaining bespoke SQLite workarounds for the next year.**

### Why the "4-Week Rewrite" Fear Is Overstated
At 14 GB and 5,000 DAU B2B traffic, you do **not** need complex zero-downtime dual-write orchestration. Schedule a **15-minute Sunday 03:00 UTC maintenance window**, run `pgloader` (or a typed Go copy script) with row-count + checksum verification, flip the DSN, and keep the SQLite snapshot as instant rollback. For a Go service using standard `database/sql` or `sqlc`, a focused pair of engineers can finish schema translation, staging rehearsal, and cutover in **5–7 calendar days**.

### Biggest Blindspot: Compounding Feature Tax
Every month you stay on SQLite adds irreversible feature workarounds:
- Need customer-facing full-text search or JSONB filtering on custom CRM fields? Postgres gives you `GIN` indexes natively.
- Need semantic search or AI workflow features for those mid-market pilots? `pgvector` is one extension away.
- Need a second app container for blue/green deploys without dropping WebSockets or risking file-lock corruption? Postgres unlocks stateless horizontal app nodes immediately.

### Concrete 30-Day Plan
- **Week 1**: Stand up managed PostgreSQL (RDS / Neon / Supabase) in the same region as your VPS; run a dry-run schema + 14 GB data import and benchmark your top 15 queries.
- **Week 2**: Cut over during a pre-announced 15-minute Sunday window; monitor `pg_stat_statements` and keep the SQLite VPS warm for 72 hours.
