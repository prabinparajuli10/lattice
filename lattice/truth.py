"""The right answer, worked out without SQL.

This exists so that "the query is correct" is a claim with something behind it.
The planner builds SQL; this walks the same rows in Python, following foreign
keys by hand, and aggregates each measure at its own grain. If the two agree,
two independent routes agree. If the planner and its own test both went through
the same SQL generator, agreement would prove only that the generator is
consistent with itself, which is what most of these tests actually prove.

It is deliberately slow and obvious. There is no join anywhere in it: each fact
is walked once, its dimension values are looked up through a dictionary, and
the measure is accumulated. That is the definition of the correct answer for a
star schema, and it is why fanning out is not something this code can do even
by accident.
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from decimal import Decimal

ZERO = Decimal("0.00")


class Truth:
    def __init__(self, warehouse):
        self.warehouse = warehouse
        self.customer = {c["customer_id"]: c for c in warehouse.customers}
        self.product = {p["product_id"]: p for p in warehouse.products}
        self.order = {o["order_id"]: o for o in warehouse.orders}

    # -- dimension values, resolved by following keys by hand --------------

    def dimension(self, fact_table: str, row: dict, ref: str):
        table, name = ref.split(".", 1)

        # Conformed dimensions, spelled out by hand rather than read from the
        # model. The planner learns these from `conforms_to`; if this side read
        # the same declaration the two would agree by construction and the test
        # would be worth nothing.
        if fact_table == "fct_marketing_spend":
            if ref == "dim_customer.region":
                return row["region"]
            if ref == "fct_orders.order_month":
                return row["spend_date"].replace(day=1)
            if ref == "fct_orders.order_date":
                return row["spend_date"]

        if table == "dim_customer":
            if fact_table == "dim_customer":
                return row[name]
            order = self._order_for(fact_table, row)
            if order is None:
                return None
            customer = self.customer.get(order["customer_id"])
            return customer[name] if customer else None

        if table == "dim_product":
            if fact_table != "fct_order_lines":
                raise AssertionError(
                    f"{fact_table} has no product; the planner should have "
                    f"refused this and the test should not be asking")
            product = self.product.get(row["product_id"])
            return product[name] if product else None

        if table == "fct_orders":
            order = self._order_for(fact_table, row)
            if order is None:
                return None
            return self._order_dimension(order, name)

        if table == "fct_shipments":
            if name == "carrier":
                return row["carrier"]
            if name == "ship_date":
                return row["shipped_ts"].date()

        if table == "fct_marketing_spend":
            if name == "channel":
                return row["channel"]
            if name == "spend_date":
                return row["spend_date"]
            if name == "spend_month":
                return row["spend_date"].replace(day=1)
            if name == "spend_region":
                return row["region"]

        raise AssertionError(f"{ref} is not something truth.py knows how to read")

    def _order_for(self, fact_table: str, row: dict):
        if fact_table == "fct_orders":
            return row
        if fact_table in ("fct_order_lines", "fct_shipments"):
            return self.order.get(row["order_id"])
        return None

    @staticmethod
    def _order_dimension(order: dict, name: str):
        if name == "order_date":
            return order["order_ts"].date()
        if name == "order_month":
            return order["order_ts"].date().replace(day=1)
        if name == "order_status":
            return order["status"]
        if name == "order_id":
            return order["order_id"]
        raise AssertionError(f"fct_orders has no dimension {name}")

    # -- the measures ------------------------------------------------------

    def compute(self, measures: list, dimensions: list, filters: list) -> dict:
        """Returns {dimension tuple: {measure name: value}}.

        Every measure is accumulated over its own fact and nothing else, which
        is the entire trick. A star schema answer is a set of independent
        aggregations that happen to share dimension values, and treating it as
        one big join is the thing that goes wrong.
        """
        out: dict = defaultdict(dict)

        for ref in measures:
            fact_table, name = ref.split(".", 1)
            rows = self.warehouse.rows(fact_table)
            accumulator: dict = defaultdict(lambda: {"sum": ZERO, "count": 0,
                                                     "distinct": set(),
                                                     "orders": set()})

            for row in rows:
                if not self._passes(fact_table, row, filters):
                    continue
                key = tuple(self.dimension(fact_table, row, d) for d in dimensions)
                bucket = accumulator[key]
                bucket["count"] += 1

                if name == "gross_revenue":
                    bucket["sum"] += row["gross_amount"]
                elif name == "discount":
                    bucket["sum"] += row["discount_amount"]
                elif name == "order_count":
                    bucket["distinct"].add(row["order_id"])
                elif name == "average_order_value":
                    bucket["sum"] += row["gross_amount"]
                    bucket["orders"].add(row["order_id"])
                elif name == "line_revenue":
                    bucket["sum"] += row["line_amount"]
                elif name == "units":
                    bucket["sum"] += Decimal(row["quantity"])
                elif name == "line_count":
                    pass
                elif name == "shipping_cost":
                    bucket["sum"] += row["shipping_cost"]
                elif name == "shipment_count":
                    bucket["distinct"].add(row["shipment_id"])
                elif name == "marketing_spend":
                    bucket["sum"] += row["amount"]
                elif name == "customer_count":
                    bucket["distinct"].add(row["customer_id"])
                elif name == "product_count":
                    bucket["distinct"].add(row["product_id"])
                else:
                    raise AssertionError(f"truth.py cannot compute {ref}")

            for key, bucket in accumulator.items():
                if name in ("order_count", "shipment_count", "customer_count",
                            "product_count"):
                    out[key][name] = len(bucket["distinct"])
                elif name == "line_count":
                    out[key][name] = bucket["count"]
                elif name == "average_order_value":
                    orders = len(bucket["orders"])
                    out[key][name] = (bucket["sum"] / orders) if orders else None
                else:
                    out[key][name] = bucket["sum"]

        # A key present for one measure and not another is not an error; it is
        # the reason the generated SQL uses a full outer join.
        names = [m.split(".", 1)[1] for m in measures]
        for key in out:
            for name in names:
                out[key].setdefault(name, None)

        return dict(out)

    def _passes(self, fact_table: str, row: dict, filters: list) -> bool:
        for f in filters:
            value = self.dimension(fact_table, row, f.dimension)
            if not _matches(value, f.op, f.value):
                return False
        return True


def _matches(value, op: str, target) -> bool:
    op = op.lower()
    if op == "=":
        return value == target
    if op in ("<>", "!="):
        # Matching the SQL the planner emits, which keeps NULLs rather than
        # dropping them. Plain `<>` in SQL drops them and that difference is
        # the single most common cause of two dashboards disagreeing.
        return value is None or value != target
    if op == "in":
        return value in target
    if op == "not in":
        return value is None or value not in target
    if op == ">":
        return value is not None and value > target
    if op == ">=":
        return value is not None and value >= target
    if op == "<":
        return value is not None and value < target
    if op == "<=":
        return value is not None and value <= target
    if op == "is null":
        return value is None
    if op == "is not null":
        return value is not None
    raise AssertionError(f"truth.py does not know the operator {op!r}")


def as_date(value):
    if isinstance(value, dt.datetime):
        return value.date()
    return value
