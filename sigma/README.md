# Datasets

Generated from `model/retail.toml` for snowflake. Regenerate with
`python run.py sigma`; do not edit these by hand, because the model is
the thing under version control and a hand edit here is invisible to
every check in the repo.

| Dataset | Grain | Measures | Notes |
|---|---|---|---|
| `revenue_by_region.sql` | region | gross_revenue |  |
| `lines_by_category.sql` | category | line_revenue |  |
| `revenue_and_lines_by_region.sql` | region | gross_revenue, line_revenue | joins would fan out |
| `revenue_and_shipping_by_region.sql` | region | gross_revenue, shipping_cost | joins would fan out |
| `three_facts_by_month.sql` | order_month | gross_revenue, line_revenue, shipping_cost | joins would fan out |
| `spend_and_revenue_by_region_month.sql` | region, order_month | gross_revenue, marketing_spend | joins would fan out |
| `order_and_line_counts_by_region.sql` | region | order_count, line_count | joins would fan out |
| `revenue_completed_only.sql` | region | gross_revenue |  |
| `revenue_excluding_cancelled.sql` | region | gross_revenue |  |
| `aov_by_month.sql` | order_month | average_order_value |  |
| `units_and_revenue_by_brand.sql` | brand | units, line_revenue |  |
| `grand_total.sql` | grand total | gross_revenue, marketing_spend |  |
| `shipping_by_carrier_and_status.sql` | carrier, order_status | shipping_cost |  |
| `customers_and_revenue_by_segment.sql` | segment | customer_count, gross_revenue | joins would fan out |

## Using these in a workbook

Everything is aggregated in the dataset. A workbook column references
`[gross_revenue]` directly. Wrapping it in `Sum()` double aggregates
the moment the element groups by anything, and the result is larger
than the truth rather than obviously broken, which is worse.

Filters that belong in the dataset are the ones that change what a row
means: excluding cancelled orders, restricting to a fiscal period.
Filters that belong in the workbook are the ones a reader changes while
looking at it. Pushing a reader's filter into the dataset means every
click is a new query against the warehouse.

For a drill through, point the target element at the dataset one grain
below the one being clicked, not at the raw table. The raw table has no
aggregation and no join safety, and a drill through is exactly where
somebody will first notice a number that does not add up.

## Materialization

These are cheap enough to run live. The one worth materializing is
`spend_and_revenue_by_region_month.sql`, because it scans every
marketing spend row for a result that changes once a day. Materialize
on a schedule that matches how often the underlying table lands, not
more often, and remember that a materialized dataset is a copy that can
be stale while looking current.
