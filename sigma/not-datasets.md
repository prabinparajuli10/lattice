# Questions this model will not answer

Each of these looks reasonable and has no correct answer. They are
here because somebody will ask for them, and the useful reply is the
reason rather than a number.

## revenue_by_category

an order level measure asked for below order grain.

**fct_orders cannot be broken down by dim_product.category.** category is below the grain of fct_orders. It lives on dim_product, which is only reached through fct_order_lines, and going that way duplicates every fct_orders row. Ask for a measure from fct_order_lines instead, or add a conforms_to.

One order covers several products, so there is no such thing as the order value of a category.

## revenue_by_line_id

the same mistake spelled differently.

**fct_orders cannot be broken down by fct_order_lines.order_line_id.** order_line_id is below the grain of fct_orders. fct_order_lines has many rows per fct_orders row, so reaching it would repeat every fct_orders row and every measure taken from it. one row per order sits above one row per line on an order.

## revenue_filtered_by_category

a filter that is below the grain of the measure.

**fct_orders cannot be filtered by dim_product.category.** There is no path from fct_orders to dim_product that does not duplicate rows, and no conformed dimension standing in for it. Either drop the filter or drop the measures from fct_orders.

An order is partly apparel. filtering orders by product category has no single right answer, so the layer will not pick one..

## spend_by_segment

a dimension that does not conform.

**fct_marketing_spend cannot be broken down by dim_customer.segment.** There is no relationship between fct_marketing_spend and dim_customer, in either direction, so there is no honest way to split a fct_marketing_spend measure by segment. If the two line up on a column that means the same thing on both sides, declare it with conforms_to rather than joining them.

Spend is bought by region and channel, not by customer segment. there is no honest way to split it..

