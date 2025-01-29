-- spend_and_revenue_by_region_month
--
-- two facts with no key between them, joined on conformed dimensions
--
-- marketing spend shares no key with orders. Joining them on region multiplies both sides by the other's row count.
-- Grain of the result: one row per region and order_month.
-- Measures: gross_revenue, marketing_spend
--
-- Paste into Sigma as a dataset with custom SQL. Everything is aggregated
-- here, so workbook columns reference [gross_revenue] directly and are not
-- wrapped in Sum(). Wrapping them is the usual way this gets misused.
--
-- Building this by joining the tables in the workbook UI instead gives a
-- number that is wrong and looks plausible. `python run.py prove spend_and_revenue_by_region_month` shows
-- both figures beside the one worked out by hand.

WITH agg_fct_orders AS (
  SELECT
    dc_cus.region AS "region",
    DATE_TRUNC('month', fo_ord.order_ts) AS "order_month",
    SUM(fo_ord.gross_amount) AS "gross_revenue"
  FROM analytics.main.fct_orders fo_ord
  LEFT JOIN analytics.main.dim_customer dc_cus
    ON fo_ord.customer_id = dc_cus.customer_id
  GROUP BY 1, 2
),
agg_fct_marketing_spend AS (
  SELECT
    fms_spe.region AS "region",
    DATE_TRUNC('month', fms_spe.spend_date) AS "order_month",
    SUM(fms_spe.amount) AS "marketing_spend"
  FROM analytics.main.fct_marketing_spend fms_spe
  GROUP BY 1, 2
)
SELECT
  COALESCE(agg_fct_orders."region", agg_fct_marketing_spend."region") AS "region",
  COALESCE(agg_fct_orders."order_month", agg_fct_marketing_spend."order_month") AS "order_month",
  agg_fct_orders."gross_revenue",
  agg_fct_marketing_spend."marketing_spend"
FROM agg_fct_orders
FULL OUTER JOIN agg_fct_marketing_spend
  ON EQUAL_NULL(agg_fct_orders."region", agg_fct_marketing_spend."region") AND EQUAL_NULL(agg_fct_orders."order_month", agg_fct_marketing_spend."order_month")
ORDER BY "region", "order_month"
