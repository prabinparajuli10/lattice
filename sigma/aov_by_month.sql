-- aov_by_month
--
-- a ratio measure that has to be recomputed at every level
--
-- written as a ratio of two sums, so rolling a month up to a quarter gives the right answer rather than an average of averages
-- Grain of the result: one row per order_month.
-- Measures: average_order_value
--
-- Paste into Sigma as a dataset with custom SQL. Everything is aggregated
-- here, so workbook columns reference [average_order_value] directly and are not
-- wrapped in Sum(). Wrapping them is the usual way this gets misused.

SELECT
  DATE_TRUNC('month', fo_ord.order_ts) AS "order_month",
  SUM(fo_ord.gross_amount) / NULLIF(COUNT(DISTINCT fo_ord.order_id), 0) AS "average_order_value"
FROM analytics.main.fct_orders fo_ord
GROUP BY 1
ORDER BY "order_month"
