-- lines_by_category
--
-- one fact reaching a dimension two hops away
--
-- Grain of the result: one row per category.
-- Measures: line_revenue
--
-- Paste into Sigma as a dataset with custom SQL. Everything is aggregated
-- here, so workbook columns reference [line_revenue] directly and are not
-- wrapped in Sum(). Wrapping them is the usual way this gets misused.

SELECT
  dp_pro.category AS "category",
  SUM(fol_lin.line_amount) AS "line_revenue"
FROM analytics.main.fct_order_lines fol_lin
LEFT JOIN analytics.main.dim_product dp_pro
  ON fol_lin.product_id = dp_pro.product_id
GROUP BY 1
ORDER BY "category"
