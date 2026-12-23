### Verdict: **5.0 / 10 — Instrument for 48 Hours, Split Workloads, Gate on Hard Metrics**

Your team is debating a binary migration before proving **which exact mechanism** is causing the 850ms p99 spikes. Both camps are partially guessing.

### Biggest Blindspot: Long Readers Blocking WAL Checkpoints
In SQLite WAL mode, `SQLITE_BUSY` spikes twice a week are often **not** pure write concurrency — they happen when a long-running read transaction (e.g., an analytics export or forgotten unclosed `rows.Close()` in Go) pins an old WAL snapshot. That blocks `PASSIVE` checkpoints, lets the `-wal` file balloon to gigabytes, and eventually triggers a stop-the-world `RESTART`/`TRUNCATE` checkpoint stall right when a CSV import arrives.

### Decision Matrix

| Signal Measured Over Next 48h | Root Cause | Right Move |
| :--- | :--- | :--- |
| WAL size spikes > 1 GB during CSVs | Unclosed readers / checkpoint starvation | Fix reader lifetimes + dedicated checkpoint cadence |
| Writer queue depth spikes only during CSVs | Unchunked bulk writes | Background chunked worker (stay on SQLite) |
| Non-CSV steady p95 write wait > 150ms | True write-ceiling saturation | Schedule managed Postgres cutover |

### Concrete 30-Day Plan
1. **Hours 0–48**: Log WAL file size, checkpoint duration, active read transaction age, and lock-wait histograms by endpoint.
2. **Days 3–5**: Fix any leaked read transactions and move CSV imports to chunked background batches.
3. **Day 14 Gate**: Review real p99 numbers. Stay on SQLite if `SQLITE_BUSY` drops to `0.00%`; only pull the Postgres trigger if non-batch traffic genuinely saturates a single writer.
