-- order_and_line_counts_by_region
--
-- counts at two grains
--
-- Grain of the result: one row per region.
-- Measures: order_count, line_count
--
-- Paste into Sigma as a dataset with custom SQL. Everything is aggregated
-- here, so workbook columns reference [order_count] directly and are not
-- wrapped in Sum(). Wrapping them is the usual way this gets misused.
--
-- Building this by joining the tables in the workbook UI instead gives a
-- number that is wrong and looks plausible. `python run.py prove order_and_line_counts_by_region` shows
-- both figures beside the one worked out by hand.

WITH agg_fct_orders AS (
  SELECT
    dc_cus.region AS "region",
    COUNT(DISTINCT fo_ord.order_id) AS "order_count"
  FROM analytics.main.fct_orders fo_ord
  LEFT JOIN analytics.main.dim_customer dc_cus
    ON fo_ord.customer_id = dc_cus.customer_id
  GROUP BY 1
),
agg_fct_order_lines AS (
  SELECT
    dc_cus.region AS "region",
    COUNT(*) AS "line_count"
  FROM analytics.main.fct_order_lines fol_lin
  LEFT JOIN analytics.main.fct_orders fo_ord
    ON fol_lin.order_id = fo_ord.order_id
  LEFT JOIN analytics.main.dim_customer dc_cus
    ON fo_ord.customer_id = dc_cus.customer_id
  GROUP BY 1
)
SELECT
  COALESCE(agg_fct_orders."region", agg_fct_order_lines."region") AS "region",
  agg_fct_orders."order_count",
  agg_fct_order_lines."line_count"
FROM agg_fct_orders
FULL OUTER JOIN agg_fct_order_lines
  ON EQUAL_NULL(agg_fct_orders."region", agg_fct_order_lines."region")
ORDER BY "region"
