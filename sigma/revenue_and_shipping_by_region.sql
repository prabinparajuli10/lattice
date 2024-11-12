-- revenue_and_shipping_by_region
--
-- the shipment fan trap
--
-- an order can ship in more than one parcel
-- Grain of the result: one row per region.
-- Measures: gross_revenue, shipping_cost
--
-- Paste into Sigma as a dataset with custom SQL. Everything is aggregated
-- here, so workbook columns reference [gross_revenue] directly and are not
-- wrapped in Sum(). Wrapping them is the usual way this gets misused.
--
-- Building this by joining the tables in the workbook UI instead gives a
-- number that is wrong and looks plausible. `python run.py prove revenue_and_shipping_by_region` shows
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
agg_fct_shipments AS (
  SELECT
    dc_cus.region AS "region",
    SUM(fs_shi.shipping_cost) AS "shipping_cost"
  FROM analytics.main.fct_shipments fs_shi
  LEFT JOIN analytics.main.fct_orders fo_ord
    ON fs_shi.order_id = fo_ord.order_id
  LEFT JOIN analytics.main.dim_customer dc_cus
    ON fo_ord.customer_id = dc_cus.customer_id
  GROUP BY 1
)
SELECT
  COALESCE(agg_fct_orders."region", agg_fct_shipments."region") AS "region",
  agg_fct_orders."gross_revenue",
  agg_fct_shipments."shipping_cost"
FROM agg_fct_orders
FULL OUTER JOIN agg_fct_shipments
  ON EQUAL_NULL(agg_fct_orders."region", agg_fct_shipments."region")
ORDER BY "region"
