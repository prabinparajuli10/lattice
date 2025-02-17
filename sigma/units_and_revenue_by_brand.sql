-- units_and_revenue_by_brand
--
-- two measures from the same fact, so one aggregation
--
-- Grain of the result: one row per brand.
-- Measures: units, line_revenue
--
-- Paste into Sigma as a dataset with custom SQL. Everything is aggregated
-- here, so workbook columns reference [units] directly and are not
-- wrapped in Sum(). Wrapping them is the usual way this gets misused.

SELECT
  dp_pro.brand AS "brand",
  SUM(fol_lin.quantity) AS "units",
  SUM(fol_lin.line_amount) AS "line_revenue"
FROM analytics.main.fct_order_lines fol_lin
LEFT JOIN analytics.main.dim_product dp_pro
  ON fol_lin.product_id = dp_pro.product_id
GROUP BY 1
ORDER BY "brand"
