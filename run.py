#!/usr/bin/env python3
"""lattice: a semantic model, and SQL generated from it that cannot fan out.

    python run.py check                     # read the model and check it
    python run.py verify                    # check the model against the data
    python run.py sql revenue_and_lines_by_region
    python run.py sql revenue_by_region --dialect snowflake
    python run.py run  revenue_and_lines_by_region
    python run.py prove revenue_and_lines_by_region
    python run.py test                      # every case against truth.py
    python run.py cases
    python run.py sigma                     # dataset SQL for Sigma
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import sys
from decimal import Decimal

from lattice import cases as case_module
from lattice import model as model_module
from lattice import plan as plan_module
from lattice import sql as sql_module
from lattice import warehouse as warehouse_module
from lattice.truth import Truth

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_PATH = os.path.join(HERE, "model", "retail.toml")

GREEN = "\033[32m"
RED = "\033[31m"
YELLOW = "\033[33m"
DIM = "\033[2m"
OFF = "\033[0m"

# Money is compared to the cent. Ratios get a hair of tolerance, because
# DuckDB's decimal division and Python's do not round identically and the
# difference is not a bug in either.
CENT = Decimal("0.01")
RATIO_TOLERANCE = Decimal("0.000001")


def _c():
    if sys.stdout.isatty():
        return GREEN, RED, YELLOW, DIM, OFF
    return "", "", "", "", ""


_cache: dict = {}


def _warehouse():
    if "wh" not in _cache:
        _cache["wh"] = warehouse_module.build()
    return _cache["wh"]


def _connection():
    if "con" not in _cache:
        _cache["con"] = warehouse_module.load(_warehouse())
    return _cache["con"]


def _model():
    if "model" not in _cache:
        _cache["model"] = model_module.load(MODEL_PATH)
    return _cache["model"]


# ---------------------------------------------------------------------------


def cmd_check(args) -> int:
    green, red, _, dim, off = _c()
    model = model_module.load(args.path)
    print(f"{len(model.tables)} tables, {len(model.relationships)} relationships, "
          f"dialect {model.dialect}")
    measures = sum(len(t.measures) for t in model.tables.values())
    dimensions = sum(len(t.dimensions) for t in model.tables.values())
    print(f"{measures} measures, {dimensions} dimensions")
    print()
    problems = model_module.check(model)
    if not problems:
        print(f"{green}nothing wrong with the model itself{off}")
        print(f"{dim}`verify` checks it against the data, which is a different "
              f"question{off}")
        return 0
    for problem in problems:
        print(f"  {red}{problem}{off}")
    print()
    print(f"{len(problems)} problems")
    return 1


def cmd_verify(args) -> int:
    """Do the relationships the model promises actually hold in the data?

    A model can be internally consistent and still wrong. `many_to_one` is a
    claim about rows, and the usual way it becomes false is that somebody loaded
    a day twice and a key that was unique last week is not unique this week.
    """
    green, red, yellow, dim, off = _c()
    model = _model()
    con = _connection()
    failures = 0

    print("primary keys")
    for table in model.tables.values():
        if not table.primary_key:
            continue
        columns = ", ".join(table.primary_key)
        row = con.execute(
            f"SELECT COUNT(*), COUNT(DISTINCT ({columns})) FROM {table.sql_table}"
        ).fetchone()
        if row[0] != row[1]:
            failures += 1
            print(f"  {red}not unique{off}  {table.name}.{columns}: "
                  f"{row[0]:,} rows, {row[1]:,} distinct")
        else:
            print(f"  {green}unique{off}      {table.name}.{columns}  "
                  f"{row[0]:,} rows")

    print()
    print("relationships")
    for relationship in model.relationships:
        many = model.table(relationship.many)
        one = model.table(relationship.one)
        many_columns = ", ".join(c for c, _ in relationship.on)
        one_columns = ", ".join(c for _, c in relationship.on)

        # The claim is that each many row matches at most one row on the one
        # side. Checking it as a count of matches, not as a foreign key, because
        # a foreign key would already have failed the load.
        worst = con.execute(f"""
            SELECT COALESCE(MAX(n), 0) FROM (
                SELECT COUNT(*) AS n
                FROM {many.sql_table} m
                JOIN {one.sql_table} o ON {' AND '.join(
                    f'm.{a} = o.{b}' for a, b in relationship.on)}
                GROUP BY {', '.join(f'm.{c}' for c in many.primary_key)}
            )""").fetchone()[0]

        orphans = con.execute(f"""
            SELECT COUNT(*) FROM {many.sql_table} m
            LEFT JOIN {one.sql_table} o ON {' AND '.join(
                f'm.{a} = o.{b}' for a, b in relationship.on)}
            WHERE o.{one.primary_key[0]} IS NULL
              AND m.{relationship.on[0][0]} IS NOT NULL""").fetchone()[0]

        if worst > 1:
            failures += 1
            print(f"  {red}fans out{off}    {relationship.name}: one "
                  f"{many.name} row matches up to {worst} rows in {one.name}. "
                  f"The model says many to one and the data says otherwise.")
        else:
            print(f"  {green}holds{off}       {relationship.name}  "
                  f"{many_columns} -> {one_columns}")
        if orphans:
            print(f"  {yellow}orphans{off}     {relationship.name}: "
                  f"{orphans:,} {many.name} rows point at a {one.name} that is "
                  f"not there. The generated SQL keeps them with a LEFT JOIN "
                  f"rather than losing them.")

    print()
    if failures:
        print(f"{red}{failures} promises the data does not keep{off}")
    else:
        print(f"{green}every relationship in the model holds in the data{off}")
    return 1 if failures else 0


def cmd_cases(args) -> int:
    _, _, _, dim, off = _c()
    for case in case_module.CASES:
        mark = "refuse" if case.expect == "refuse" else "      "
        trap = " (fan trap)" if case.fan_trap else ""
        print(f"  {mark}  {case.key:<34} {case.what}{trap}")
    print()
    print(f"{len(case_module.CASES)} cases, "
          f"{sum(1 for c in case_module.CASES if c.expect == 'refuse')} of them "
          f"questions the layer has to decline")
    return 0


def _plan(case) -> plan_module.Plan:
    return plan_module.plan(_model(), case.query)


def cmd_sql(args) -> int:
    green, red, _, dim, off = _c()
    case = case_module.BY_KEY.get(args.case)
    if case is None:
        print(f"no case {args.case}. Try `cases`.")
        return 2
    try:
        plan = _plan(case)
    except plan_module.PlanError as error:
        print(f"{red}refused{off}  {error.message}")
        if error.suggestion:
            print(f"         {error.suggestion}")
        return 0 if case.expect == "refuse" else 1

    for note in plan.notes:
        print(f"{dim}-- {note}{off}")
    print(sql_module.render(_model(), plan, args.dialect))
    if args.naive:
        print(f"{dim}-- and the query somebody would build in the workbook UI:{off}")
        print(sql_module.naive(_model(), plan, args.dialect))
    return 0


def _fetch(sql: str) -> list:
    return _connection().execute(sql).fetchall()


def cmd_run(args) -> int:
    green, red, _, dim, off = _c()
    case = case_module.BY_KEY.get(args.case)
    if case is None:
        print(f"no case {args.case}. Try `cases`.")
        return 2
    try:
        plan = _plan(case)
    except plan_module.PlanError as error:
        print(f"{red}refused{off}  {error.message}")
        if error.suggestion:
            print(f"         {error.suggestion}")
        return 0

    sql = sql_module.render(_model(), plan)
    rows = _fetch(sql)
    headers = plan.dimension_names + [m.name for f in plan.facts for m in f.measures]
    _print_table(headers, rows[:args.limit])
    if len(rows) > args.limit:
        print(f"  {dim}... {len(rows) - args.limit} more rows{off}")
    return 0


def cmd_prove(args) -> int:
    """Run the planned query, the naive one, and the answer worked out by hand."""
    green, red, yellow, dim, off = _c()
    case = case_module.BY_KEY.get(args.case)
    if case is None:
        print(f"no case {args.case}. Try `cases`.")
        return 2
    if case.expect == "refuse":
        print(f"{case.key} is a case the layer refuses. Use `sql` to see why.")
        return 0

    plan = _plan(case)
    truth = Truth(_warehouse())
    expected = truth.compute(case.query.measures, case.query.dimensions,
                             case.query.filters)

    measure_names = [m.name for f in plan.facts for m in f.measures]
    planned = _index(_fetch(sql_module.render(_model(), plan)),
                     len(plan.dimension_names), measure_names)

    print(f"{case.key}: {case.what}")
    if case.notes:
        print(f"{dim}{case.notes}{off}")
    print()

    naive_rows = None
    if len(plan.facts) > 1 or case.fan_trap:
        try:
            naive_rows = _index(_fetch(sql_module.naive(_model(), plan)),
                                len(plan.dimension_names), measure_names)
        except Exception as error:                       # noqa: BLE001
            print(f"{dim}the naive join would not even run: {error}{off}")

    keys = sorted(expected, key=lambda k: tuple(str(x) for x in k))
    headers = (plan.dimension_names
               + [f"{n} (worked out)" for n in measure_names]
               + [f"{n} (lattice)" for n in measure_names]
               + ([f"{n} (naive join)" for n in measure_names] if naive_rows else []))

    table = []
    wrong_naive = 0
    for key in keys[:args.limit]:
        row = list(key)
        for name in measure_names:
            row.append(_fmt(expected[key].get(name)))
        for name in measure_names:
            row.append(_fmt(planned.get(key, {}).get(name)))
        if naive_rows:
            for name in measure_names:
                value = naive_rows.get(key, {}).get(name)
                if not _equal(expected[key].get(name), value):
                    wrong_naive += 1
                    row.append(f"{red}{_fmt(value)}{off}")
                else:
                    row.append(_fmt(value))
        table.append(row)

    _print_table(headers, table)
    print()

    mismatches = [k for k in keys
                  if any(not _equal(expected[k].get(n), planned.get(k, {}).get(n))
                         for n in measure_names)]
    if mismatches:
        print(f"  {red}lattice disagrees with the hand worked answer on "
              f"{len(mismatches)} of {len(keys)} rows{off}")
    else:
        print(f"  {green}lattice matches the hand worked answer on all "
              f"{len(keys)} rows{off}")
    if naive_rows:
        if wrong_naive:
            print(f"  {red}the naive join is wrong in {wrong_naive} cells{off}")
        else:
            print(f"  {yellow}the naive join happens to be right here{off}")
    return 1 if mismatches else 0


def cmd_test(args) -> int:
    green, red, _, dim, off = _c()
    truth = Truth(_warehouse())
    model = _model()
    failures = 0

    for case in case_module.CASES:
        try:
            plan = plan_module.plan(model, case.query)
        except plan_module.PlanError as error:
            if case.expect != "refuse":
                failures += 1
                print(f"  {red}FAIL{off}    {case.key}: refused a question it "
                      f"should answer ({error.message})")
            elif case.because and case.because not in (
                    error.message + " " + error.suggestion):
                failures += 1
                print(f"  {red}FAIL{off}    {case.key}: refused for the wrong "
                      f"reason")
                print(f"          wanted the words {case.because!r}")
                print(f"          got {error.message} {error.suggestion}")
            else:
                print(f"  {green}refused{off} {case.key:<34} {case.what}")
            continue

        if case.expect == "refuse":
            failures += 1
            print(f"  {red}FAIL{off}    {case.key}: answered a question it "
                  f"should have refused")
            continue

        measure_names = [m.name for f in plan.facts for m in f.measures]
        expected = truth.compute(case.query.measures, case.query.dimensions,
                                 case.query.filters)
        got = _index(_fetch(sql_module.render(model, plan)),
                     len(plan.dimension_names), measure_names)

        bad = []
        for key, values in expected.items():
            for name in measure_names:
                if not _equal(values.get(name), got.get(key, {}).get(name)):
                    bad.append((key, name, values.get(name),
                                got.get(key, {}).get(name)))
        extra = set(got) - set(expected)

        if bad or extra:
            failures += 1
            print(f"  {red}FAIL{off}    {case.key}")
            for key, name, want, have in bad[:3]:
                print(f"          {key} {name}: wanted {want}, got {have}")
            if extra:
                print(f"          {len(extra)} rows the hand worked answer "
                      f"does not have")
        else:
            trap = f" {dim}(a naive join gets this wrong){off}" if case.fan_trap else ""
            print(f"  {green}ok{off}      {case.key:<34} {len(expected)} rows{trap}")

    print()
    total = len(case_module.CASES)
    print(f"  {total - failures}/{total} cases agree with the answer worked out "
          f"by hand in truth.py")
    if not failures:
        print(f"  {dim}nothing in that comparison went through the SQL "
              f"generator twice{off}")
    return 1 if failures else 0


def cmd_sigma(args) -> int:
    """Dataset SQL to paste into Sigma, one per case."""
    from lattice.sigma import export

    target = args.out or os.path.join(HERE, "sigma")
    written = export(_model(), case_module.CASES, target, args.dialect)
    print(f"{len(written)} dataset files written to "
          f"{os.path.relpath(target, HERE)}")
    for name in written:
        print(f"  {name}")
    return 0


# ---------------------------------------------------------------------------


def _index(rows: list, dimension_count: int, measure_names: list) -> dict:
    out = {}
    for row in rows:
        key = tuple(_norm(v) for v in row[:dimension_count])
        out[key] = {name: row[dimension_count + i]
                    for i, name in enumerate(measure_names)}
    return out


def _norm(value):
    if isinstance(value, dt.datetime):
        return value.date()
    return value


def _equal(want, have) -> bool:
    if want is None and have is None:
        return True
    if want is None or have is None:
        return False
    if isinstance(want, Decimal) or isinstance(have, Decimal):
        want = Decimal(str(want))
        have = Decimal(str(have))
        if want == want.to_integral_value() and have == have.to_integral_value():
            return want == have
        # Money to the cent; anything with more scale than that is a ratio.
        if want.as_tuple().exponent >= -2 and have.as_tuple().exponent >= -2:
            return want.quantize(CENT) == have.quantize(CENT)
        return abs(want - have) <= RATIO_TOLERANCE * max(abs(want), Decimal(1))
    return want == have


def _fmt(value) -> str:
    if value is None:
        return "-"
    if isinstance(value, Decimal):
        if value == value.to_integral_value():
            return f"{value:,.0f}"
        return f"{value:,.2f}"
    if isinstance(value, float):
        return f"{value:,.2f}"
    return str(value)


def _print_table(headers: list, rows: list) -> None:
    widths = [len(h) for h in headers]
    rendered = []
    for row in rows:
        cells = [c if isinstance(c, str) else _fmt(c) for c in row]
        rendered.append(cells)
        for i, cell in enumerate(cells):
            widths[i] = max(widths[i], len(_visible(cell)))
    print("  " + "  ".join(h.ljust(widths[i]) for i, h in enumerate(headers)))
    print("  " + "  ".join("-" * widths[i] for i in range(len(headers))))
    for cells in rendered:
        parts = []
        for i, cell in enumerate(cells):
            pad = widths[i] - len(_visible(cell))
            parts.append(cell + " " * pad)
        print("  " + "  ".join(parts))


def _visible(text: str) -> str:
    import re
    return re.sub(r"\033\[[0-9;]*m", "", text)


def main() -> int:
    parser = argparse.ArgumentParser(prog="lattice", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("check", help="read the model and check it")
    p.add_argument("path", nargs="?", default=MODEL_PATH)
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("verify", help="check the model's promises against the data")
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("cases", help="the query corpus")
    p.set_defaults(func=cmd_cases)

    p = sub.add_parser("sql", help="the SQL for one case")
    p.add_argument("case")
    p.add_argument("--dialect", default="")
    p.add_argument("--naive", action="store_true",
                   help="also print the query a workbook join would build")
    p.set_defaults(func=cmd_sql)

    p = sub.add_parser("run", help="run one case against the warehouse")
    p.add_argument("case")
    p.add_argument("-n", "--limit", type=int, default=20)
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("prove", help="planned, naive and hand worked, side by side")
    p.add_argument("case")
    p.add_argument("-n", "--limit", type=int, default=15)
    p.set_defaults(func=cmd_prove)

    p = sub.add_parser("test", help="every case against truth.py")
    p.set_defaults(func=cmd_test)

    p = sub.add_parser("sigma", help="write dataset SQL for Sigma")
    p.add_argument("-o", "--out", default="")
    p.add_argument("--dialect", default="snowflake")
    p.set_defaults(func=cmd_sigma)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
