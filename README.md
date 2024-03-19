# lattice

A semantic model, and SQL generated from it that cannot fan out.

Sigma pushes down to the warehouse and lets a business user join tables in the
workbook UI. That is most of why people buy it, and it is also how a dashboard
ends up showing revenue four times larger than revenue. Join orders to order
lines, sum the order amount, and the answer is multiplied by the average number
of lines per order. Nothing errors. The number is plausible, it goes in a deck,
and somebody in finance finds it six weeks later.

This is the layer that sits under the workbook so that cannot happen.

## Run it

```
pip install -r requirements.txt      # duckdb, and nothing else
python run.py check                  # read the model, check it
python run.py verify                 # check its promises against the data
python run.py test                   # every query against a hand worked answer
python run.py prove revenue_and_lines_by_region
python run.py sql revenue_by_region --dialect snowflake
python run.py sigma                  # dataset SQL to paste into Sigma
```

DuckDB stands in for the warehouse. It is the closest thing to Snowflake or
BigQuery that runs in process with no account, and the generator emits all three
dialects from the same model.

## The proof

```
$ python run.py prove revenue_and_lines_by_region

  region  gross_revenue      line_revenue    gross_revenue  line_revenue   gross_revenue
          (worked out)       (worked out)    (lattice)      (lattice)      (naive join)
  ------  -----------------  --------------  -------------  -------------  -------------
  East    558,810.68         558,810.68      558,810.68     558,810.68     2,467,929.94
  North   427,016.91         427,016.91      427,016.91     427,016.91     1,791,322.38
  South   537,258.08         537,258.08      537,258.08     537,258.08     2,301,185.51
  West    747,291.24         747,291.24      747,291.24     747,291.24     3,252,214.49

  lattice matches the hand worked answer on all 4 rows
  the naive join is wrong in 4 cells
```

`gross_revenue` and `line_revenue` are the same money counted two ways, so they
have to be equal. Under a join they are not, by a factor of about four and a
half, which is the average lines per order in this data.

```
$ python run.py test
  18/18 cases agree with the answer worked out by hand in truth.py
  nothing in that comparison went through the SQL generator twice
```

That last line is the point of `truth.py`. It walks the same rows in Python,
follows the foreign keys by hand, and aggregates each measure on its own with no
join anywhere in it. When the generated SQL and that agree, two independent
routes agree. Most tests of a SQL generator compare its output against itself
and prove only that it is consistent.

## The rule the whole thing rests on

A join from the many side to the one side cannot duplicate rows. A join the
other way can.

So the planner only traverses `many` to `one`, and when a question needs the
other direction it says so instead of guessing. `fct_order_lines` can reach
`dim_product`, and `fct_orders` cannot, so `line_revenue by category` works and
`gross_revenue by category` is refused. That refusal is correct: one order
covers several products, and there is no such thing as the order value of a
category.

That removes the fan trap. It does not remove the chasm trap, where two facts at
different grains are both wanted on one chart. The answer there is not a better
join, it is not joining. Each fact is aggregated on its own to the dimensions
asked for and the two aggregates are lined up afterwards, with a full outer join
so a month present in one and not the other survives.

Four of the eighteen cases have no answer, and that is deliberate. A semantic
layer that answers every question is one that answers some of them wrongly.

## Things the model can say

**`conforms_to`.** Marketing spend shares no key with orders. It lines up on
region and month, which is a conformed dimension and not a foreign key. Declared
that way, the planner aggregates each side separately and joins the results;
joining the tables would multiply both by the other's row count.

**`standalone = true`.** Marketing spend is related to nothing on purpose. The
checker cannot tell that apart from a relationship somebody forgot to write, so
the model has to say which, and until it does the checker treats it as a
problem.

**`agg = "custom"`.** Average order value is written as a ratio of two sums, not
as `AVG`. An average of averages is not an average, and the model rejects `AVG`
outright because it is right at one level and wrong at every level above it with
nothing to say which level you are looking at.

**Negative filters keep NULLs.** `status <> 'cancelled'` in plain SQL silently
drops rows where status is NULL. The generated form is
`(status IS NULL OR status <> 'cancelled')`. This is the single most common
reason two dashboards over the same table disagree.

**Joins are LEFT, never INNER.** An inner join to a dimension drops fact rows
with a missing key. A missing key is a data quality problem to report, not a row
to lose quietly. `verify` counts the orphans and says so.

## check and verify are different questions

`check` reads the model on its own: measures with an aggregation that does not
roll up, a relationship joining to a non key column, two relationships between
the same pair, a table with no declared grain.

`verify` runs the model's promises against the warehouse. `many_to_one` is a
claim about rows, and the usual way it becomes false is that somebody loaded a
day twice and a key that was unique last week is not unique this week. A model
can be internally perfect and still wrong.

```
$ python run.py verify
primary keys
  unique      fct_orders.order_id  1,400 rows
  ...
relationships
  holds       lines_to_orders  order_id -> order_id
  ...
every relationship in the model holds in the data
```

## Three dialects

The same model emits DuckDB, Snowflake and BigQuery. What differs is small and
all of it bites:

- Null safe equality is `IS NOT DISTINCT FROM`, `EQUAL_NULL(a, b)`, and
  `IS NOT DISTINCT FROM` again.
- Snowflake folds unquoted identifiers to upper case, so they are quoted, which
  keeps the column names in a workbook matching the names in the model. Sigma
  binds to them by name.
- BigQuery takes `DATE_TRUNC` arguments the other way round with the unit
  unquoted, so the untranslated version does not run at all.

That last one was written into the dialect classes and then not called, so the
BigQuery output was wrong until `run.py sql --dialect bigquery` was actually
looked at. Adding Redshift or Databricks is one more subclass.

## What comes out for Sigma

`python run.py sigma` writes one dataset per answerable case, plus an index and
a file listing the questions the model refuses and why.

Everything is aggregated in the dataset, so a workbook column references
`[gross_revenue]` directly rather than `Sum([gross_revenue])`. Wrapping an
already aggregated column in another `Sum` is how these get misused, and it
produces a number that is too large rather than obviously broken.

The generated headers carry the grain, the measures, and for the fan trap cases
a note saying which command shows the wrong number beside the right one. The
index covers where a filter belongs (dataset if it changes what a row means,
workbook if a reader changes it while looking), how to point a drill through at
the grain below rather than at the raw table, and which of these is worth
materializing.

Control references are written as `{{control_id}}`. Confirm the exact spelling
against your workspace before relying on it.

## Layout

```
model/retail.toml         the model. Everything else is generated from it.
lattice/model.py          parse it, and refuse a bad one
lattice/plan.py           join paths, fan out, conformed dimensions
lattice/sql.py            three dialects
lattice/warehouse.py      the DuckDB stand in and its data
lattice/truth.py          the same answers worked out without SQL
lattice/cases.py          eighteen questions and what each should do
lattice/sigma.py          dataset export
run.py                    CLI
```

## What this is not

It is not a general query engine. There is no `HAVING`, no window function, no
nested subquery in a measure. Everything a workbook element actually needs is a
grouped aggregate with filters, and stopping there is what keeps the planner
small enough to be sure about.

The Sigma side is dataset SQL and written guidance, not an API integration.
Nothing here calls Sigma; the datasets are pasted in, which is how a semantic
layer usually lands in a workspace anyway.
