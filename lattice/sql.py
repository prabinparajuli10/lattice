"""Turning a plan into SQL, for three warehouses that are almost the same.

The differences that matter here are small and they all bite. Null safe
equality is spelled three ways. Identifier quoting is two. BigQuery has no
three part `database.schema.table` in the way Snowflake does. None of this is
interesting, which is exactly why it belongs in one file rather than scattered
through the planner.
"""

from __future__ import annotations

from .plan import FactPlan, Plan


class Dialect:
    name = "duckdb"
    quote = '"'

    def table(self, database: str, schema: str, table: str) -> str:
        parts = [p for p in (database, schema, table) if p]
        return ".".join(parts)

    def identifier(self, name: str) -> str:
        return f"{self.quote}{name}{self.quote}"

    def null_safe_equal(self, left: str, right: str) -> str:
        return f"{left} IS NOT DISTINCT FROM {right}"

    def date_trunc(self, unit: str, expression: str) -> str:
        return f"DATE_TRUNC('{unit}', {expression})"


class DuckDB(Dialect):
    name = "duckdb"


class Snowflake(Dialect):
    name = "snowflake"

    def null_safe_equal(self, left: str, right: str) -> str:
        # Snowflake has no IS NOT DISTINCT FROM. EQUAL_NULL is the same thing
        # and is the reason this method exists at all.
        return f"EQUAL_NULL({left}, {right})"

    def identifier(self, name: str) -> str:
        # Snowflake folds unquoted identifiers to upper case. Quoting them keeps
        # the column names in a workbook matching the ones in the model, which
        # matters because Sigma binds to them by name.
        return f'"{name}"'


class BigQuery(Dialect):
    name = "bigquery"
    quote = "`"

    def table(self, database: str, schema: str, table: str) -> str:
        # project.dataset.table, and the whole thing is one backticked name.
        parts = [p for p in (database, schema, table) if p]
        return f"`{'.'.join(parts)}`"

    def identifier(self, name: str) -> str:
        return f"`{name}`"

    def date_trunc(self, unit: str, expression: str) -> str:
        # Arguments the other way round, and the unit is bare.
        return f"DATE_TRUNC({expression}, {unit.upper()})"


DIALECTS = {"duckdb": DuckDB, "snowflake": Snowflake, "bigquery": BigQuery}


def translate(expression: str, dialect: Dialect) -> str:
    """Rewrite the handful of functions the three warehouses spell differently.

    The model is written once, in the DuckDB and Snowflake spelling, and the
    BigQuery form is derived. Only `DATE_TRUNC` needs this today, and it needs
    it badly: BigQuery takes the same two arguments the other way round and the
    unit unquoted, so the untranslated version is not a subtly different result,
    it is a query that does not run.

    Anything more elaborate than this belongs in a view in the warehouse rather
    than in a longer rewriter here.
    """
    if dialect.name != "bigquery":
        return expression

    out = expression
    marker = "DATE_TRUNC("
    index = out.upper().find(marker)
    while index != -1:
        start = index + len(marker)
        depth = 1
        i = start
        while i < len(out) and depth:
            if out[i] == "(":
                depth += 1
            elif out[i] == ")":
                depth -= 1
            i += 1
        inner = out[start:i - 1]

        # Split on the first comma that is not inside brackets.
        depth = 0
        split = -1
        for j, char in enumerate(inner):
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
            elif char == "," and depth == 0:
                split = j
                break
        if split == -1:
            index = out.upper().find(marker, i)
            continue

        unit = inner[:split].strip().strip("'\"")
        target = inner[split + 1:].strip()
        # Through the dialect method, so the spelling lives in one place and
        # adding Redshift or Databricks later means one more subclass.
        replacement = dialect.date_trunc(unit, target)
        out = out[:index] + replacement + out[i:]
        index = out.upper().find(marker, index + len(replacement))

    return out


def dialect_for(name: str) -> Dialect:
    if name not in DIALECTS:
        raise ValueError(f"{name!r} is not a dialect this generator knows; "
                         f"try {', '.join(sorted(DIALECTS))}")
    return DIALECTS[name]()


# ---------------------------------------------------------------------------


def render(model, plan: Plan, dialect_name: str = "") -> str:
    dialect = dialect_for(dialect_name or model.dialect)

    ctes = [_fact_cte(model, fact, plan, dialect) for fact in plan.facts]

    if plan.single_fact:
        # One fact means no outer join and no COALESCE, so the SQL a person
        # reads is the SQL they would have written.
        body = ctes[0][1]
        sql = body
    else:
        parts = [f"{name} AS (\n{indent(body)}\n)" for name, body in ctes]
        sql = "WITH " + ",\n".join(parts) + "\n" + _combine(plan, dialect)

    order = _order_by(plan, dialect)
    if order:
        sql += f"\n{order}"
    if plan.query.limit:
        sql += f"\nLIMIT {plan.query.limit}"
    return sql + "\n"


def _fact_cte(model, fact: FactPlan, plan: Plan, dialect: Dialect):
    select: list = []
    group: list = []

    for i, name in enumerate(plan.dimension_names, start=1):
        owner, dimension = fact.dimension_sql[name]
        alias = fact.aliases[owner.name]
        expression = translate(owner.dimension_sql(dimension.name, alias), dialect)
        select.append(f"{expression} AS {dialect.identifier(name)}")
        group.append(str(i))

    for measure in fact.measures:
        select.append(f"{translate(measure.expression(fact.alias), dialect)} AS "
                      f"{dialect.identifier(measure.name)}")

    lines = ["SELECT", indent(",\n".join(select))]
    lines.append(f"FROM {dialect.table(model.database, model.schema, fact.table.sql_table)} "
                 f"{fact.alias}")

    for hop in fact.joins:
        left = fact.aliases[hop.from_table]
        right = fact.aliases[hop.to_table]
        conditions = " AND ".join(
            f"{left}.{many_column} = {right}.{one_column}"
            for many_column, one_column in hop.relationship.on)
        target = model.table(hop.to_table)
        # LEFT, not INNER. An inner join here would silently drop fact rows
        # whose dimension key is missing, and a missing key is a data quality
        # problem to report rather than a row to lose.
        lines.append(
            f"LEFT JOIN {dialect.table(model.database, model.schema, target.sql_table)} "
            f"{right}\n  ON {conditions}")

    if fact.filters:
        conditions = []
        for owner, dimension, f in fact.filters:
            alias = fact.aliases.get(owner.name, fact.alias)
            conditions.append(
                f.sql(translate(owner.dimension_sql(dimension.name, alias), dialect)))
        lines.append("WHERE " + "\n  AND ".join(conditions))

    if group:
        lines.append("GROUP BY " + ", ".join(group))

    return fact.cte_name, "\n".join(lines)


def _combine(plan: Plan, dialect: Dialect) -> str:
    first = plan.facts[0]
    select: list = []

    for name in plan.dimension_names:
        # COALESCE across every fact, because a month present in spend and not
        # in orders is a real month and dropping it is how a chart quietly
        # starts at February.
        columns = [f"{f.cte_name}.{dialect.identifier(name)}" for f in plan.facts]
        select.append(f"COALESCE({', '.join(columns)}) AS {dialect.identifier(name)}")

    for fact in plan.facts:
        for measure in fact.measures:
            select.append(f"{fact.cte_name}.{dialect.identifier(measure.name)}")

    lines = ["SELECT", indent(",\n".join(select)), f"FROM {first.cte_name}"]

    for fact in plan.facts[1:]:
        if plan.dimension_names:
            conditions = " AND ".join(
                dialect.null_safe_equal(
                    f"{first.cte_name}.{dialect.identifier(name)}",
                    f"{fact.cte_name}.{dialect.identifier(name)}")
                for name in plan.dimension_names)
            # FULL OUTER, so a dimension value present on one side and not the
            # other survives. Anything narrower answers a different question
            # from the one that was asked.
            lines.append(f"FULL OUTER JOIN {fact.cte_name}\n  ON {conditions}")
        else:
            lines.append(f"CROSS JOIN {fact.cte_name}")

    return "\n".join(lines)


def _order_by(plan: Plan, dialect: Dialect) -> str:
    if plan.query.order_by:
        parts = []
        for entry in plan.query.order_by:
            name, _, direction = entry.partition(" ")
            parts.append(f"{dialect.identifier(name)} {direction.upper()}".strip())
        return "ORDER BY " + ", ".join(parts)
    if plan.dimension_names:
        return "ORDER BY " + ", ".join(
            dialect.identifier(n) for n in plan.dimension_names)
    return ""


def indent(text: str, spaces: int = 2) -> str:
    pad = " " * spaces
    return "\n".join(pad + line for line in text.splitlines())


# ---------------------------------------------------------------------------


def naive(model, plan: Plan, dialect_name: str = "") -> str:
    """The query somebody would build by joining everything in the workbook UI.

    This is not used to answer anything. It is generated so that `lattice prove`
    can run it beside the planned query and show the two numbers, because
    "trust me, the join fans out" is a much weaker argument than a column of
    figures that are wrong by exactly the average number of lines per order.
    """
    dialect = dialect_for(dialect_name or model.dialect)

    tables: list = []
    aliases: dict = {}
    for fact in plan.facts:
        if fact.table.name not in aliases:
            aliases[fact.table.name] = fact.alias
            tables.append(fact.table.name)
        for hop in fact.joins:
            for name in (hop.from_table, hop.to_table):
                if name not in aliases:
                    aliases[name] = fact.aliases.get(name, _short(name))
                    tables.append(name)

    root = tables[0]
    lines = [f"FROM {dialect.table(model.database, model.schema, model.table(root).sql_table)} "
             f"{aliases[root]}"]
    joined = {root}
    remaining = [t for t in tables if t != root]

    guard = 0
    while remaining and guard < 50:
        guard += 1
        for name in list(remaining):
            relationship = _any_relationship(model, name, joined)
            if relationship is None:
                continue
            other = relationship.one if relationship.many == name else relationship.many
            left = aliases[other]
            right = aliases[name]
            many_alias = right if relationship.many == name else left
            one_alias = left if relationship.many == name else right
            conditions = " AND ".join(
                f"{many_alias}.{many_column} = {one_alias}.{one_column}"
                for many_column, one_column in relationship.on)
            target = model.table(name)
            lines.append(
                f"LEFT JOIN {dialect.table(model.database, model.schema, target.sql_table)} "
                f"{right}\n  ON {conditions}")
            joined.add(name)
            remaining.remove(name)

    select: list = []
    group: list = []
    for i, name in enumerate(plan.dimension_names, start=1):
        owner, dimension = plan.facts[0].dimension_sql[name]
        alias = aliases.get(owner.name, plan.facts[0].alias)
        select.append(
            f"{translate(owner.dimension_sql(dimension.name, alias), dialect)} AS "
            f"{dialect.identifier(name)}")
        group.append(str(i))
    for fact in plan.facts:
        for measure in fact.measures:
            select.append(
                f"{translate(measure.expression(aliases[fact.table.name]), dialect)} AS "
                f"{dialect.identifier(measure.name)}")

    sql = "SELECT\n" + indent(",\n".join(select)) + "\n" + "\n".join(lines)
    if group:
        sql += "\nGROUP BY " + ", ".join(group)
    if plan.dimension_names:
        sql += "\nORDER BY " + ", ".join(
            dialect.identifier(n) for n in plan.dimension_names)
    return sql + "\n"


def _any_relationship(model, table_name: str, joined: set):
    for relationship in model.relationships:
        if relationship.many == table_name and relationship.one in joined:
            return relationship
        if relationship.one == table_name and relationship.many in joined:
            return relationship
    return None


def _short(name: str) -> str:
    parts = name.split("_")
    return "".join(p[0] for p in parts) + "_" + parts[-1][:3]
