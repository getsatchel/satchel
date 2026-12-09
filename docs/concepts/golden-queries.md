# Golden queries & metric graduation

Golden queries turn questions your team asks repeatedly into verified, parameterised queries that agents run directly via `run_golden_query` — and that can graduate into governed dbt or Cube metrics once widely relied on.

## How golden queries are discovered

Satchel proposes golden queries in the **Inbox** from two sources:

1. **High-confidence praised answers:** A question with positive feedback, no negative feedback, and a high-confidence `report_answer`.
2. **Repeated query patterns:** Each answer's final `run_sql` or `query_metrics` call gets a *fingerprint* (the query shape with filter literals lifted into typed `:name` parameters). When a shape recurs across your team within 30 days:
   - at least **3 users** (`pattern_min_users`)
   - at least **5 questions** (`pattern_min_questions`)
   - at least **2 distinct value sets** (`pattern_min_param_sets`)
   Satchel drafts one parameterised golden query suggestion with the observed values. Questions with a 👎, low confidence, or sensitive sessions are excluded.

Accepting a golden query automatically adds a `sql_equivalent` case to the **Golden queries** eval suite (opt-out checkbox in the Inbox). If that eval case later fails, the golden query is ranked as stale and a hygiene suggestion appears ([Evals](evals.md#the-golden-queries-suite)).

## Parameterised golden queries

Declare `:name` placeholders in SQL and describe their types and allowed values under `parameters`:

```yaml
question: Revenue by region for a period
connection: warehouse
sql: |
  select region, sum(amount) as revenue
  from analytics.orders
  where ordered_at >= :start and ordered_at < :end and status in (:statuses)
  group by region
parameters:
  - name: start
    type: date            # date, timestamp, number, text or boolean
    description: First day of the period
  - name: end
    type: date
  - name: statuses
    type: text
    list: true            # for IN (...)
    allowed: [completed, shipped, returned]
```

Every `:name` in the SQL must be declared and every declared parameter used (Postgres casts like `::date` are ignored). When an agent calls `run_golden_query`, Satchel validates every value against its type and `allowed` list, injects it into the parsed `sqlglot` AST as a literal (never raw string interpolation), and executes it through the read-only SQL gateway.

Golden queries defined as a `metric_query` support parameters the same way using `":name"` filter values:

```yaml
question: Revenue by month for a period
metric_query:
  metrics: [revenue]
  dimensions: ["order_date:month"]
  filters:
    - {dimension: order_date, operator: gte, value: ":start"}
    - {dimension: order_date, operator: lt, value: ":end"}
parameters:
  - {name: start, type: date}
  - {name: end, type: date}
```

## Graduating golden queries to metrics

On each curation run, Satchel checks published SQL golden queries that meet all three criteria:

- Used by at least **10 distinct users** in the last **90 days** (`metric_min_users`, `metric_window_days`).
- Passing its case in the **Golden queries** eval suite for at least **30 days** (`metric_eval_days`).
- SQL is a single aggregation (`SUM`, `COUNT`, `COUNT(DISTINCT)`, `AVG`, `MIN`, `MAX`) over one table, grouped by columns or `DATE_TRUNC` (joins, subqueries, CTEs, window functions, and `HAVING` are excluded).

Satchel then creates one of two Inbox suggestions:

- **Propose a metric (`promote_to_metric`):** When no metric computes the query and the connection has a dbt or Cube source for that table, Satchel drafts a YAML snippet (dbt semantic model + metric, or Cube cube + measure). Curators **Copy** or **Download** it into their repo and click **Mark as added** — Satchel never writes to your project.
- **Rewrite to `metric_query` (`metric_available`):** Once a published metric computes the same number (including after syncing a newly proposed metric), Satchel suggests rewriting the golden query to a parameterised `metric_query`. The old SQL stays in version history and the eval case verifies parity.

> **Testing on small workspaces:** Lower the thresholds temporarily with:
> `satchel workspace curation -w main --set pattern_min_users=1 --set metric_min_users=1 --set metric_eval_days=0`
> and restore defaults with `--reset`.
