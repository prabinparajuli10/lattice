"""Writing the planned queries out as Sigma datasets.

Sigma pushes down to the warehouse. A workbook element is a query, and the
question is only ever which query. Left to the workbook UI, a user who drags
orders and order lines onto the same table gets a join and gets it wrong; given
a dataset that already answers the question, they get the right number and
cannot get any other one.

So the datasets here are the boundary. Each one is a query somebody asked for,
already aggregated at the grain the element needs, with the joins settled. What
is left in the workbook is formatting, sorting and controls.

Two things about the generated SQL are worth knowing before pasting it in.

Controls appear as `{{control_id}}`. Confirm the exact spelling against the
Sigma workspace you are in before relying on it; the templating is documented
and it is the kind of thing worth checking rather than assuming.

Aggregation is done in the dataset, not in the workbook. That means a workbook
column is `[gross_revenue]` and not `Sum([gross_revenue])`. Wrapping an
already aggregated column in another `Sum` is the most common way one of these
datasets gets misused, and it produces a number that is silently too large the
moment the element groups by anything.
"""

from __future__ import annotations

import os

from . import sql as sql_module
from .plan import PlanError, plan as make_plan

HEADER = """\
-- {key}
--
-- {what}
--{notes}
-- Grain of the result: one row per {grain}.
-- Measures: {measures}
--
-- Paste into Sigma as a dataset with custom SQL. Everything is aggregated
-- here, so workbook columns reference [{first_measure}] directly and are not
-- wrapped in Sum(). Wrapping them is the usual way this gets misused.
{fan_note}"""

FAN_NOTE = """--
-- Building this by joining the tables in the workbook UI instead gives a
-- number that is wrong and looks plausible. `python run.py prove {key}` shows
-- both figures beside the one worked out by hand.
"""

PARAMETERISED = """\
--
-- With a date control, replace the date predicate with a Sigma control
-- reference. Confirm the control id spelling in your workspace first.
--
--   WHERE {column} BETWEEN {{{{date_range_start}}}} AND {{{{date_range_end}}}}
"""


def export(model, cases, directory: str, dialect: str = "snowflake") -> list:
    os.makedirs(directory, exist_ok=True)
    written: list = []

    for case in cases:
        try:
            plan = make_plan(model, case.query)
        except PlanError:
            # A question the layer refuses is not a dataset. It goes in the
            # notes file instead, so the reason survives somewhere a person
            # will find it when they ask for it again in three weeks.
            continue

        measures = [m.name for f in plan.facts for m in f.measures]
        grain = " and ".join(plan.dimension_names) or "the whole period"
        notes = f"\n-- {case.notes}" if case.notes else ""
        header = HEADER.format(
            key=case.key, what=case.what, notes=notes, grain=grain,
            measures=", ".join(measures), first_measure=measures[0],
            fan_note=FAN_NOTE.format(key=case.key) if case.fan_trap else "")

        body = sql_module.render(model, plan, dialect)
        path = os.path.join(directory, f"{case.key}.sql")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(header + "\n" + body)
        written.append(os.path.basename(path))

    refused = [c for c in cases if c.expect == "refuse"]
    if refused:
        path = os.path.join(directory, "not-datasets.md")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(_refusals(model, refused))
        written.append(os.path.basename(path))

    written.append(os.path.basename(_index(model, cases, directory, dialect)))
    return written


def _refusals(model, cases) -> str:
    lines = [
        "# Questions this model will not answer",
        "",
        "Each of these looks reasonable and has no correct answer. They are",
        "here because somebody will ask for them, and the useful reply is the",
        "reason rather than a number.",
        "",
    ]
    for case in cases:
        try:
            make_plan(model, case.query)
        except PlanError as error:
            lines.append(f"## {case.key}")
            lines.append("")
            lines.append(f"{case.what}.")
            lines.append("")
            lines.append(f"**{error.message}.** {error.suggestion}")
            if case.notes:
                lines.append("")
                lines.append(case.notes.capitalize() + ".")
            lines.append("")
    return "\n".join(lines) + "\n"


def _index(model, cases, directory: str, dialect: str) -> str:
    lines = [
        "# Datasets",
        "",
        f"Generated from `model/retail.toml` for {dialect}. Regenerate with",
        "`python run.py sigma`; do not edit these by hand, because the model is",
        "the thing under version control and a hand edit here is invisible to",
        "every check in the repo.",
        "",
        "| Dataset | Grain | Measures | Notes |",
        "|---|---|---|---|",
    ]
    for case in cases:
        try:
            plan = make_plan(model, case.query)
        except PlanError:
            continue
        measures = ", ".join(m.name for f in plan.facts for m in f.measures)
        grain = ", ".join(plan.dimension_names) or "grand total"
        note = "joins would fan out" if case.fan_trap else ""
        lines.append(f"| `{case.key}.sql` | {grain} | {measures} | {note} |")

    lines += [
        "",
        "## Using these in a workbook",
        "",
        "Everything is aggregated in the dataset. A workbook column references",
        "`[gross_revenue]` directly. Wrapping it in `Sum()` double aggregates",
        "the moment the element groups by anything, and the result is larger",
        "than the truth rather than obviously broken, which is worse.",
        "",
        "Filters that belong in the dataset are the ones that change what a row",
        "means: excluding cancelled orders, restricting to a fiscal period.",
        "Filters that belong in the workbook are the ones a reader changes while",
        "looking at it. Pushing a reader's filter into the dataset means every",
        "click is a new query against the warehouse.",
        "",
        "For a drill through, point the target element at the dataset one grain",
        "below the one being clicked, not at the raw table. The raw table has no",
        "aggregation and no join safety, and a drill through is exactly where",
        "somebody will first notice a number that does not add up.",
        "",
        "## Materialization",
        "",
        "These are cheap enough to run live. The one worth materializing is",
        "`spend_and_revenue_by_region_month.sql`, because it scans every",
        "marketing spend row for a result that changes once a day. Materialize",
        "on a schedule that matches how often the underlying table lands, not",
        "more often, and remember that a materialized dataset is a copy that can",
        "be stale while looking current.",
    ]

    path = os.path.join(directory, "README.md")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    return path
