-- revenue_and_lines_by_region
--
-- two facts at different grains that have to agree
--
-- gross_revenue and line_revenue are the same money counted two ways, so they have to come out equal. Under a naive join one of them is multiplied by the average number of lines.
-- Grain of the result: one row per region.
-- Measures: gross_revenue, line_revenue
--
-- Paste into Sigma as a dataset with custom SQL. Everything is aggregated
-- here, so workbook columns reference [gross_revenue] directly and are not
-- wrapped in Sum(). Wrapping them is the usual way this gets misused.
--
-- Building this by joining the tables in the workbook UI instead gives a
-- number that is wrong and looks plausible. `python run.py prove revenue_and_lines_by_region` shows
-- both figures beside the one worked out by hand.

WITH agg_fct_orders AS (
  SELECT
    dc_cus.region AS "region",
    SUM(fo_ord.gross_amount) AS "gross_revenue"
  FROM analytics.main.fct_orders fo_ord
  LEFT JOIN analytics.main.dim_customer dc_cus
    ON fo_ord.customer_id = dc_cus.customer_id
  GROUP BY 1
),
agg_fct_order_lines AS (
  SELECT
    dc_cus.region AS "region",
    SUM(fol_lin.line_amount) AS "line_revenue"
  FROM analytics.main.fct_order_lines fol_lin
  LEFT JOIN analytics.main.fct_orders fo_ord
    ON fol_lin.order_id = fo_ord.order_id
  LEFT JOIN analytics.main.dim_customer dc_cus
    ON fo_ord.customer_id = dc_cus.customer_id
  GROUP BY 1
)
SELECT
  COALESCE(agg_fct_orders."region", agg_fct_order_lines."region") AS "region",
  agg_fct_orders."gross_revenue",
  agg_fct_order_lines."line_revenue"
FROM agg_fct_orders
FULL OUTER JOIN agg_fct_order_lines
  ON EQUAL_NULL(agg_fct_orders."region", agg_fct_order_lines."region")
ORDER BY "region"
