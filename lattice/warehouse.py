"""A small warehouse to run the generated SQL against.

DuckDB, because it is the closest thing to Snowflake or BigQuery that runs in
process with no account and no credentials. The SQL the planner emits for
DuckDB is the same shape it emits for the other two; what differs is in
`sql.py` and is a handful of spellings.

The rows are built in Python first and then loaded, which matters. `truth.py`
computes the expected answers from those same Python rows without going near
SQL, so when the planned query and the expected answer agree it is two
independent routes agreeing, not one route agreeing with itself.

Amounts are Decimal from end to end. A float sum over sixty thousand order
lines does not land on the same number twice, and a revenue figure that changes
between two runs of the same dashboard is a support ticket nobody can close.
"""

from __future__ import annotations

import datetime as dt
import random
from dataclasses import dataclass, field
from decimal import Decimal

REGIONS = ["North", "South", "East", "West"]
SEGMENTS = ["SMB", "Mid-Market", "Enterprise"]
CATEGORIES = ["Apparel", "Home", "Outdoor", "Electronics", "Grocery"]
BRANDS = ["Ashgrove", "Brightwell", "Calder", "Denmoor", "Eastvale", "Fenwick"]
CHANNELS = ["Paid Search", "Paid Social", "Email", "Affiliate"]
CARRIERS = ["Ridgeway", "Trellis Post", "Nordline"]
STATUSES = ["completed", "completed", "completed", "completed",
            "returned", "cancelled"]

START = dt.date(2025, 1, 1)
END = dt.date(2025, 12, 31)


@dataclass
class Warehouse:
    customers: list = field(default_factory=list)
    products: list = field(default_factory=list)
    orders: list = field(default_factory=list)
    order_lines: list = field(default_factory=list)
    shipments: list = field(default_factory=list)
    marketing_spend: list = field(default_factory=list)

    def rows(self, table: str) -> list:
        return {
            "dim_customer": self.customers,
            "dim_product": self.products,
            "fct_orders": self.orders,
            "fct_order_lines": self.order_lines,
            "fct_shipments": self.shipments,
            "fct_marketing_spend": self.marketing_spend,
        }[table]

    def summary(self) -> str:
        return (f"{len(self.customers)} customers, {len(self.products)} products, "
                f"{len(self.orders)} orders, {len(self.order_lines)} order lines, "
                f"{len(self.shipments)} shipments, "
                f"{len(self.marketing_spend)} spend rows")


def money(value: float) -> Decimal:
    return Decimal(str(round(value, 2))).quantize(Decimal("0.01"))


def build(seed: int = 20260805) -> Warehouse:
    rng = random.Random(seed)
    warehouse = Warehouse()

    for i in range(1, 61):
        warehouse.customers.append({
            "customer_id": f"C{i:04d}",
            "region": rng.choice(REGIONS),
            "segment": rng.choice(SEGMENTS),
            "signup_date": START - dt.timedelta(days=rng.randint(30, 900)),
        })

    for i in range(1, 41):
        warehouse.products.append({
            "product_id": f"P{i:04d}",
            "category": rng.choice(CATEGORIES),
            "brand": rng.choice(BRANDS),
            "unit_cost": money(rng.uniform(3, 90)),
        })

    days = (END - START).days + 1
    line_number = 0
    shipment_number = 0

    for i in range(1, 1401):
        customer = rng.choice(warehouse.customers)
        day = START + dt.timedelta(days=rng.randrange(days))
        order_ts = dt.datetime.combine(
            day, dt.time(rng.randint(6, 22), rng.randint(0, 59)))
        status = rng.choice(STATUSES)
        order_id = f"O{i:06d}"

        # One to six lines. The average is what the fan trap multiplies by, so
        # it is worth it being visibly more than one.
        gross = Decimal("0.00")
        for _ in range(rng.randint(1, 6)):
            line_number += 1
            product = rng.choice(warehouse.products)
            quantity = rng.randint(1, 8)
            unit_price = money(float(product["unit_cost"]) * rng.uniform(1.4, 2.6))
            line_amount = money(float(unit_price) * quantity)
            gross += line_amount
            warehouse.order_lines.append({
                "order_line_id": f"L{line_number:07d}",
                "order_id": order_id,
                "product_id": product["product_id"],
                "quantity": quantity,
                "unit_price": unit_price,
                "line_amount": line_amount,
            })

        # gross_amount is exactly the sum of its lines. That is what makes the
        # fan trap easy to see: gross_revenue and line_revenue have to come out
        # identical, and under a naive join one of them does not.
        warehouse.orders.append({
            "order_id": order_id,
            "customer_id": customer["customer_id"],
            "order_ts": order_ts,
            "status": status,
            "gross_amount": gross,
            "discount_amount": money(float(gross) * rng.choice([0, 0, 0.05, 0.1])),
            "currency": "USD",
        })

        if status == "completed":
            # An order can ship in more than one parcel. This is the whole
            # reason shipments fan out against orders.
            for _ in range(rng.choices([1, 2, 3], weights=[70, 25, 5])[0]):
                shipment_number += 1
                warehouse.shipments.append({
                    "shipment_id": f"S{shipment_number:07d}",
                    "order_id": order_id,
                    "shipped_ts": order_ts + dt.timedelta(days=rng.randint(1, 6)),
                    "carrier": rng.choice(CARRIERS),
                    "shipping_cost": money(rng.uniform(3, 28)),
                })

    spend_number = 0
    day = START
    while day <= END:
        for region in REGIONS:
            for channel in CHANNELS:
                spend_number += 1
                warehouse.marketing_spend.append({
                    "spend_id": f"M{spend_number:07d}",
                    "spend_date": day,
                    "channel": channel,
                    "region": region,
                    "amount": money(rng.uniform(80, 900)),
                })
        day += dt.timedelta(days=1)

    return warehouse


# ---------------------------------------------------------------------------

DDL = """
CREATE OR REPLACE TABLE dim_customer (
    customer_id VARCHAR PRIMARY KEY,
    region VARCHAR,
    segment VARCHAR,
    signup_date DATE
);
CREATE OR REPLACE TABLE dim_product (
    product_id VARCHAR PRIMARY KEY,
    category VARCHAR,
    brand VARCHAR,
    unit_cost DECIMAL(18,2)
);
CREATE OR REPLACE TABLE fct_orders (
    order_id VARCHAR PRIMARY KEY,
    customer_id VARCHAR,
    order_ts TIMESTAMP,
    status VARCHAR,
    gross_amount DECIMAL(18,2),
    discount_amount DECIMAL(18,2),
    currency VARCHAR
);
CREATE OR REPLACE TABLE fct_order_lines (
    order_line_id VARCHAR PRIMARY KEY,
    order_id VARCHAR,
    product_id VARCHAR,
    quantity INTEGER,
    unit_price DECIMAL(18,2),
    line_amount DECIMAL(18,2)
);
CREATE OR REPLACE TABLE fct_shipments (
    shipment_id VARCHAR PRIMARY KEY,
    order_id VARCHAR,
    shipped_ts TIMESTAMP,
    carrier VARCHAR,
    shipping_cost DECIMAL(18,2)
);
CREATE OR REPLACE TABLE fct_marketing_spend (
    spend_id VARCHAR PRIMARY KEY,
    spend_date DATE,
    channel VARCHAR,
    region VARCHAR,
    amount DECIMAL(18,2)
);
"""

COLUMNS = {
    "dim_customer": ["customer_id", "region", "segment", "signup_date"],
    "dim_product": ["product_id", "category", "brand", "unit_cost"],
    "fct_orders": ["order_id", "customer_id", "order_ts", "status",
                   "gross_amount", "discount_amount", "currency"],
    "fct_order_lines": ["order_line_id", "order_id", "product_id", "quantity",
                        "unit_price", "line_amount"],
    "fct_shipments": ["shipment_id", "order_id", "shipped_ts", "carrier",
                      "shipping_cost"],
    "fct_marketing_spend": ["spend_id", "spend_date", "channel", "region",
                            "amount"],
}


def load(warehouse: Warehouse, path: str = ":memory:"):
    import duckdb

    con = duckdb.connect(path)
    # Attached as `analytics` so that the three part names the planner emits
    # resolve unchanged. The generated SQL is meant to be pasted into Snowflake
    # or a Sigma dataset without editing, and a harness that quietly rewrites
    # the table names is testing something other than what ships.
    con.execute("ATTACH ':memory:' AS analytics")
    con.execute("USE analytics")
    con.execute(DDL)
    for table, columns in COLUMNS.items():
        rows = [tuple(row[c] for c in columns) for row in warehouse.rows(table)]
        placeholders = ", ".join("?" * len(columns))
        con.executemany(f"INSERT INTO {table} VALUES ({placeholders})", rows)
    return con
