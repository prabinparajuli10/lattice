-- shipping_by_carrier_and_status
--
-- a fact reaching a dimension on another fact, upward
--
-- shipments to orders is many to one, so this direction is safe
-- Grain of the result: one row per carrier and order_status.
-- Measures: shipping_cost
--
-- Paste into Sigma as a dataset with custom SQL. Everything is aggregated
-- here, so workbook columns reference [shipping_cost] directly and are not
-- wrapped in Sum(). Wrapping them is the usual way this gets misused.

SELECT
  fs_shi.carrier AS "carrier",
  fo_ord.status AS "order_status",
  SUM(fs_shi.shipping_cost) AS "shipping_cost"
FROM analytics.main.fct_shipments fs_shi
LEFT JOIN analytics.main.fct_orders fo_ord
  ON fs_shi.order_id = fo_ord.order_id
GROUP BY 1, 2
ORDER BY "carrier", "order_status"
