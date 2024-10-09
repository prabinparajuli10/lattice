-- grand_total
--
-- no dimensions at all
--
-- two single row aggregates, so the join between them is one row by one row
-- Grain of the result: one row per the whole period.
-- Measures: gross_revenue, marketing_spend
--
-- Paste into Sigma as a dataset with custom SQL. Everything is aggregated
-- here, so workbook columns reference [gross_revenue] directly and are not
-- wrapped in Sum(). Wrapping them is the usual way this gets misused.

WITH agg_fct_orders AS (
  SELECT
    SUM(fo_ord.gross_amount) AS "gross_revenue"
  FROM analytics.main.fct_orders fo_ord
),
agg_fct_marketing_spend AS (
  SELECT
    SUM(fms_spe.amount) AS "marketing_spend"
  FROM analytics.main.fct_marketing_spend fms_spe
)
SELECT
  agg_fct_orders."gross_revenue",
  agg_fct_marketing_spend."marketing_spend"
FROM agg_fct_orders
CROSS JOIN agg_fct_marketing_spend
