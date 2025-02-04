-- three_facts_by_month
--
-- three grains on one chart, which is the chasm trap
--
-- Grain of the result: one row per order_month.
-- Measures: gross_revenue, line_revenue, shipping_cost
--
-- Paste into Sigma as a dataset with custom SQL. Everything is aggregated
-- here, so workbook columns reference [gross_revenue] directly and are not
-- wrapped in Sum(). Wrapping them is the usual way this gets misused.
--
-- Building this by joining the tables in the workbook UI instead gives a
-- number that is wrong and looks plausible. `python run.py prove three_facts_by_month` shows
-- both figures beside the one worked out by hand.

WITH agg_fct_orders AS (
  SELECT
    DATE_TRUNC('month', fo_ord.order_ts) AS "order_month",
    SUM(fo_ord.gross_amount) AS "gross_revenue"
  FROM analytics.main.fct_orders fo_ord
  GROUP BY 1
),
agg_fct_order_lines AS (
  SELECT
    DATE_TRUNC('month', fo_ord.order_ts) AS "order_month",
    SUM(fol_lin.line_amount) AS "line_revenue"
  FROM analytics.main.fct_order_lines fol_lin
  LEFT JOIN analytics.main.fct_orders fo_ord
    ON fol_lin.order_id = fo_ord.order_id
  GROUP BY 1
),
agg_fct_shipments AS (
  SELECT
    DATE_TRUNC('month', fo_ord.order_ts) AS "order_month",
    SUM(fs_shi.shipping_cost) AS "shipping_cost"
  FROM analytics.main.fct_shipments fs_shi
  LEFT JOIN analytics.main.fct_orders fo_ord
    ON fs_shi.order_id = fo_ord.order_id
  GROUP BY 1
)
SELECT
  COALESCE(agg_fct_orders."order_month", agg_fct_order_lines."order_month", agg_fct_shipments."order_month") AS "order_month",
  agg_fct_orders."gross_revenue",
  agg_fct_order_lines."line_revenue",
  agg_fct_shipments."shipping_cost"
FROM agg_fct_orders
FULL OUTER JOIN agg_fct_order_lines
  ON EQUAL_NULL(agg_fct_orders."order_month", agg_fct_order_lines."order_month")
FULL OUTER JOIN agg_fct_shipments
  ON EQUAL_NULL(agg_fct_orders."order_month", agg_fct_shipments."order_month")
ORDER BY "order_month"
