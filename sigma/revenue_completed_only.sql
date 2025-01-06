-- revenue_completed_only
--
-- a filter on the fact itself
--
-- Grain of the result: one row per region.
-- Measures: gross_revenue
--
-- Paste into Sigma as a dataset with custom SQL. Everything is aggregated
-- here, so workbook columns reference [gross_revenue] directly and are not
-- wrapped in Sum(). Wrapping them is the usual way this gets misused.

SELECT
  dc_cus.region AS "region",
  SUM(fo_ord.gross_amount) AS "gross_revenue"
FROM analytics.main.fct_orders fo_ord
LEFT JOIN analytics.main.dim_customer dc_cus
  ON fo_ord.customer_id = dc_cus.customer_id
WHERE fo_ord.status = 'completed'
GROUP BY 1
ORDER BY "region"
