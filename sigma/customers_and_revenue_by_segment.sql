-- customers_and_revenue_by_segment
--
-- a measure taken from a dimension table
--
-- customer_count has to count customers, not customers repeated once per order
-- Grain of the result: one row per segment.
-- Measures: customer_count, gross_revenue
--
-- Paste into Sigma as a dataset with custom SQL. Everything is aggregated
-- here, so workbook columns reference [customer_count] directly and are not
-- wrapped in Sum(). Wrapping them is the usual way this gets misused.
--
-- Building this by joining the tables in the workbook UI instead gives a
-- number that is wrong and looks plausible. `python run.py prove customers_and_revenue_by_segment` shows
-- both figures beside the one worked out by hand.

WITH agg_dim_customer AS (
  SELECT
    dc_cus.segment AS "segment",
    COUNT(DISTINCT dc_cus.customer_id) AS "customer_count"
  FROM analytics.main.dim_customer dc_cus
  GROUP BY 1
),
agg_fct_orders AS (
  SELECT
    dc_cus.segment AS "segment",
    SUM(fo_ord.gross_amount) AS "gross_revenue"
  FROM analytics.main.fct_orders fo_ord
  LEFT JOIN analytics.main.dim_customer dc_cus
    ON fo_ord.customer_id = dc_cus.customer_id
  GROUP BY 1
)
SELECT
  COALESCE(agg_dim_customer."segment", agg_fct_orders."segment") AS "segment",
  agg_dim_customer."customer_count",
  agg_fct_orders."gross_revenue"
FROM agg_dim_customer
FULL OUTER JOIN agg_fct_orders
  ON EQUAL_NULL(agg_dim_customer."segment", agg_fct_orders."segment")
ORDER BY "segment"
