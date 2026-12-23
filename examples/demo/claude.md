### Verdict: **4.0 / 10 — Defer 90 Days, Prep a Clean Migration Seam**

Hold off on a full migration while runway is 6 months, **but** treat the next 90 days as a deliberate staging window rather than kicking the can blindly.

### Where SQLite Still Fits — And Where It Won't
Fixing `SQLITE_BUSY` via chunked imports and a write queue is straightforward and buys you 6–12 months of headroom on a single NVMe VPS. However, the decision isn't purely about write TPS.

### Biggest Blindspot: Enterprise Compliance & Multi-Node HA
You mentioned **3 mid-market B2B deals in pilot**. Mid-market security questionnaires routinely ask for:
- Automated point-in-time recovery (PITR) with documented RPO/RTO;
- Zero-downtime failover across availability zones or read replicas for analytics exports.

You can cover PITR today with **Litestream** streaming WAL segments to S3 in under half a day. What you *cannot* easily fake later is multi-region active failover or concurrent heavy analytical queries without moving off single-node SQLite. Migrating a clean 15 GB database is **5x easier** than migrating a tangled 120 GB database with SQLite-only queries baked into 80 handlers.

### Concrete 30-Day Plan
1. **Day 1–2**: Fix CSV batching + add Litestream continuous WAL replication to object storage and test a full restore drill.
2. **Day 3–14**: Introduce a thin repository/SQL boundary for any new features and ban new SQLite-specific syntax (`GLOB`, untyped columns, implicit coercions).
3. **Set a hard trigger**: Commit to migrating in Q3 if (a) post-fix p95 write wait exceeds 150ms, or (b) a signed mid-market contract requires multi-node HA.
