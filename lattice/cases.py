"""The query corpus.

Eighteen questions a workbook would ask. Fourteen of them have an answer and
four of them do not, and the four that do not are the point: a semantic layer
that answers every question is a semantic layer that answers some of them
wrongly.

Each case names what it is testing. `expect` is either `run`, meaning the
generated SQL has to agree with `truth.py`, or `refuse`, meaning the planner has
to decline and say something specific about why.

Written before the planner.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .plan import Filter, Query


@dataclass
class Case:
    key: str
    what: str
    query: Query
    expect: str = "run"                # run | refuse
    because: str = ""                  # substring the refusal has to contain
    fan_trap: bool = False             # a naive join gets this wrong
    notes: str = ""


CASES = [
    Case("revenue_by_region",
         "one fact, one join to a dimension",
         Query(measures=["fct_orders.gross_revenue"],
               dimensions=["dim_customer.region"])),

    Case("lines_by_category",
         "one fact reaching a dimension two hops away",
         Query(measures=["fct_order_lines.line_revenue"],
               dimensions=["dim_product.category"])),

    Case("revenue_and_lines_by_region",
         "two facts at different grains that have to agree",
         Query(measures=["fct_orders.gross_revenue",
                         "fct_order_lines.line_revenue"],
               dimensions=["dim_customer.region"]),
         fan_trap=True,
         notes="gross_revenue and line_revenue are the same money counted two "
               "ways, so they have to come out equal. Under a naive join one "
               "of them is multiplied by the average number of lines."),

    Case("revenue_and_shipping_by_region",
         "the shipment fan trap",
         Query(measures=["fct_orders.gross_revenue",
                         "fct_shipments.shipping_cost"],
               dimensions=["dim_customer.region"]),
         fan_trap=True,
         notes="an order can ship in more than one parcel"),

    Case("three_facts_by_month",
         "three grains on one chart, which is the chasm trap",
         Query(measures=["fct_orders.gross_revenue",
                         "fct_order_lines.line_revenue",
                         "fct_shipments.shipping_cost"],
               dimensions=["fct_orders.order_month"]),
         fan_trap=True),

    Case("spend_and_revenue_by_region_month",
         "two facts with no key between them, joined on conformed dimensions",
         Query(measures=["fct_orders.gross_revenue",
                         "fct_marketing_spend.marketing_spend"],
               dimensions=["dim_customer.region", "fct_orders.order_month"]),
         fan_trap=True,
         notes="marketing spend shares no key with orders. Joining them on "
               "region multiplies both sides by the other's row count."),

    Case("order_and_line_counts_by_region",
         "counts at two grains",
         Query(measures=["fct_orders.order_count", "fct_order_lines.line_count"],
               dimensions=["dim_customer.region"]),
         fan_trap=True),

    Case("revenue_completed_only",
         "a filter on the fact itself",
         Query(measures=["fct_orders.gross_revenue"],
               dimensions=["dim_customer.region"],
               filters=[Filter("fct_orders.order_status", "=", "completed")])),

    Case("revenue_excluding_cancelled",
         "a negative filter, which is where NULLs get dropped",
         Query(measures=["fct_orders.gross_revenue"],
               dimensions=["dim_customer.region"],
               filters=[Filter("fct_orders.order_status", "<>", "cancelled")]),
         notes="plain `status <> 'cancelled'` silently drops rows where status "
               "is NULL. The generated SQL keeps them."),

    Case("aov_by_month",
         "a ratio measure that has to be recomputed at every level",
         Query(measures=["fct_orders.average_order_value"],
               dimensions=["fct_orders.order_month"]),
         notes="written as a ratio of two sums, so rolling a month up to a "
               "quarter gives the right answer rather than an average of "
               "averages"),

    Case("units_and_revenue_by_brand",
         "two measures from the same fact, so one aggregation",
         Query(measures=["fct_order_lines.units",
                         "fct_order_lines.line_revenue"],
               dimensions=["dim_product.brand"])),

    Case("grand_total",
         "no dimensions at all",
         Query(measures=["fct_orders.gross_revenue",
                         "fct_marketing_spend.marketing_spend"]),
         notes="two single row aggregates, so the join between them is one row "
               "by one row"),

    Case("shipping_by_carrier_and_status",
         "a fact reaching a dimension on another fact, upward",
         Query(measures=["fct_shipments.shipping_cost"],
               dimensions=["fct_shipments.carrier", "fct_orders.order_status"]),
         notes="shipments to orders is many to one, so this direction is safe"),

    Case("customers_and_revenue_by_segment",
         "a measure taken from a dimension table",
         Query(measures=["dim_customer.customer_count",
                         "fct_orders.gross_revenue"],
               dimensions=["dim_customer.segment"]),
         fan_trap=True,
         notes="customer_count has to count customers, not customers repeated "
               "once per order"),

    # -- the four that have to be refused ---------------------------------

    Case("revenue_by_category",
         "an order level measure asked for below order grain",
         Query(measures=["fct_orders.gross_revenue"],
               dimensions=["dim_product.category"]),
         expect="refuse", because="below the grain of fct_orders",
         notes="one order covers several products, so there is no such thing "
               "as the order value of a category"),

    Case("revenue_by_line_id",
         "the same mistake spelled differently",
         Query(measures=["fct_orders.gross_revenue"],
               dimensions=["fct_order_lines.order_line_id"]),
         expect="refuse", because="below the grain of fct_orders"),

    Case("revenue_filtered_by_category",
         "a filter that is below the grain of the measure",
         Query(measures=["fct_orders.gross_revenue"],
               dimensions=["dim_customer.region"],
               filters=[Filter("dim_product.category", "=", "Apparel")]),
         expect="refuse", because="cannot be filtered",
         notes="an order is partly apparel. Filtering orders by product "
               "category has no single right answer, so the layer will not "
               "pick one."),

    Case("spend_by_segment",
         "a dimension that does not conform",
         Query(measures=["fct_marketing_spend.marketing_spend"],
               dimensions=["dim_customer.segment"]),
         expect="refuse", because="no relationship",
         notes="spend is bought by region and channel, not by customer "
               "segment. There is no honest way to split it."),
]

BY_KEY = {case.key: case for case in CASES}
