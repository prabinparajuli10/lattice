"""Reading the semantic model, and refusing to load one that is wrong.

A semantic model is a set of promises the query planner acts on. `many_to_one`
is not documentation: the planner reads it and decides, on the strength of it,
that a join cannot duplicate rows. If the promise is false the planner emits
confident SQL that returns the wrong number, and nothing anywhere reports an
error.

So the promises are checked against the model first, and `lattice verify`
checks them against the data as well. Those are different checks and both are
needed. A relationship can be internally consistent and still not hold in the
warehouse, usually because somebody loaded a day twice.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field

AGGREGATIONS = {"sum", "count", "count_distinct", "min", "max", "avg", "custom"}


class ModelError(ValueError):
    pass


@dataclass
class Dimension:
    name: str
    sql: str
    type: str = "string"
    description: str = ""
    hidden: bool = False
    table: str = ""
    # A dimension on one fact that means the same thing as a dimension on
    # another, with no key between them. Month and region are the usual pair.
    # Declaring it lets the planner line two aggregates up afterwards instead of
    # joining the facts, which is the only correct way to put marketing spend
    # and revenue on the same chart.
    conforms_to: str = ""

    @property
    def ref(self) -> str:
        return f"{self.table}.{self.name}"


@dataclass
class Measure:
    name: str
    agg: str
    sql: str
    description: str = ""
    table: str = ""

    @property
    def ref(self) -> str:
        return f"{self.table}.{self.name}"

    def expression(self, alias: str) -> str:
        """The aggregate, with the table alias applied.

        A `custom` measure carries its own aggregate functions, so the column
        references inside it are qualified rather than the whole thing being
        wrapped. This is how a ratio like average order value stays correct at
        every level of a drill down: it is recomputed from its two sums at
        whatever grain is being displayed, never averaged from a lower level.
        """
        if self.agg == "custom":
            return _qualify(self.sql, alias)
        inner = "*" if self.sql == "*" else f"{alias}.{self.sql}"
        if self.agg == "count_distinct":
            return f"COUNT(DISTINCT {inner})"
        return f"{self.agg.upper()}({inner})"


@dataclass
class Table:
    name: str
    sql_table: str
    primary_key: list = field(default_factory=list)
    grain: str = ""
    description: str = ""
    standalone: bool = False
    dimensions: dict = field(default_factory=dict)
    measures: dict = field(default_factory=dict)

    def dimension_sql(self, name: str, alias: str) -> str:
        return _qualify(self.dimensions[name].sql, alias)


@dataclass
class Relationship:
    name: str
    many: str
    one: str
    on: list = field(default_factory=list)   # [[many_column, one_column], ...]


@dataclass
class Model:
    dialect: str
    database: str
    schema: str
    tables: dict = field(default_factory=dict)
    relationships: list = field(default_factory=list)

    # -- lookups -----------------------------------------------------------

    def table(self, name: str) -> Table:
        if name not in self.tables:
            raise ModelError(f"{name} is not a table in this model")
        return self.tables[name]

    def resolve_dimension(self, ref: str) -> tuple[Table, Dimension]:
        return self._resolve(ref, "dimensions", "dimension")

    def resolve_measure(self, ref: str) -> tuple[Table, Measure]:
        return self._resolve(ref, "measures", "measure")

    def _resolve(self, ref: str, attribute: str, label: str):
        if "." in ref:
            table_name, field_name = ref.split(".", 1)
            table = self.table(table_name)
            items = getattr(table, attribute)
            if field_name not in items:
                raise ModelError(f"{table_name} has no {label} called {field_name}")
            return table, items[field_name]

        # Unqualified, which is what people type. Only accepted when it is
        # unambiguous; a name that means two things in two tables is exactly the
        # situation where guessing produces a plausible wrong answer.
        hits = [(t, getattr(t, attribute)[ref]) for t in self.tables.values()
                if ref in getattr(t, attribute)]
        if not hits:
            raise ModelError(f"no {label} called {ref} anywhere in the model")
        if len(hits) > 1:
            where = ", ".join(f"{t.name}.{ref}" for t, _ in hits)
            raise ModelError(f"{ref} is ambiguous; it could be {where}")
        return hits[0]

    def relationships_from(self, table_name: str) -> list:
        return [r for r in self.relationships if r.many == table_name]

    def relationships_to(self, table_name: str) -> list:
        return [r for r in self.relationships if r.one == table_name]


def _qualify(sql: str, alias: str) -> str:
    """Prefix bare column names in a snippet with a table alias.

    Small and deliberately unclever. It walks the string and prefixes
    identifiers that are not already qualified, not a keyword, and not
    immediately followed by an opening bracket, which is how function names are
    told apart from columns. A model that needs more than this should be
    writing a view in the warehouse, not a longer expression here.
    """
    import re

    keywords = {
        "AS", "AND", "OR", "NOT", "NULL", "CASE", "WHEN", "THEN", "ELSE", "END",
        "DISTINCT", "CAST", "SUM", "COUNT", "MIN", "MAX", "AVG", "DATE", "MONTH",
        "INTERVAL", "IS", "IN", "LIKE", "BETWEEN", "TRUE", "FALSE", "DATE_TRUNC",
        "NULLIF", "COALESCE", "EXTRACT", "FROM", "CURRENT_DATE", "TIMESTAMP",
    }

    def replace(match: re.Match) -> str:
        word = match.group(0)
        start, end = match.span()
        if word.upper() in keywords:
            return word
        if "." in word:
            return word
        following = sql[end:end + 1]
        if following == "(":
            return word
        preceding = sql[max(0, start - 1):start]
        if preceding == ".":
            return word
        return f"{alias}.{word}"

    return re.sub(r"[A-Za-z_][A-Za-z0-9_]*", replace, sql)


# ---------------------------------------------------------------------------


def load(path: str) -> Model:
    with open(path, "rb") as handle:
        raw = tomllib.load(handle)

    warehouse = raw.get("warehouse", {})
    model = Model(
        dialect=warehouse.get("dialect", "duckdb"),
        database=warehouse.get("database", ""),
        schema=warehouse.get("schema", "main"),
    )

    for entry in raw.get("table", []):
        table = Table(
            name=entry["name"],
            sql_table=entry.get("sql_table", entry["name"]),
            primary_key=entry.get("primary_key", []),
            grain=entry.get("grain", ""),
            description=entry.get("description", "").strip(),
            standalone=entry.get("standalone", False),
        )
        for d in entry.get("dimension", []):
            dimension = Dimension(
                name=d["name"], sql=d["sql"], type=d.get("type", "string"),
                description=d.get("description", ""), hidden=d.get("hidden", False),
                conforms_to=d.get("conforms_to", ""), table=table.name)
            table.dimensions[dimension.name] = dimension
        for m in entry.get("measure", []):
            measure = Measure(
                name=m["name"], agg=m["agg"], sql=m["sql"],
                description=m.get("description", ""), table=table.name)
            table.measures[measure.name] = measure
        model.tables[table.name] = table

    for entry in raw.get("relationship", []):
        model.relationships.append(Relationship(
            name=entry.get("name", f"{entry['many']}_to_{entry['one']}"),
            many=entry["many"], one=entry["one"],
            on=[list(pair) for pair in entry["on"]]))

    return model


def check(model: Model) -> list[str]:
    """Everything wrong with the model, without touching the warehouse."""
    problems: list[str] = []

    for table in model.tables.values():
        if not table.primary_key:
            # Without one there is no way to know whether a join fans out, so
            # the planner has to assume the worst about every join it makes.
            problems.append(f"{table.name}: no primary key, so its grain is unknown")
        if not table.grain:
            problems.append(f"{table.name}: no grain written down")

        for measure in table.measures.values():
            if measure.agg not in AGGREGATIONS:
                problems.append(
                    f"{table.name}.{measure.name}: {measure.agg!r} is not an "
                    f"aggregation this planner knows")
            if measure.agg == "avg":
                # AVG is safe at one level and wrong at every level above it,
                # and nothing tells you which level you are looking at.
                problems.append(
                    f"{table.name}.{measure.name}: AVG does not roll up. Write "
                    f"it as a ratio of two sums with agg = \"custom\".")
            if measure.agg == "custom" and "(" not in measure.sql:
                problems.append(
                    f"{table.name}.{measure.name}: custom measure with no "
                    f"aggregate function in it")

        names = set(table.dimensions) & set(table.measures)
        if names:
            problems.append(
                f"{table.name}: {', '.join(sorted(names))} is both a dimension "
                f"and a measure")

    seen = set()
    for relationship in model.relationships:
        for side in (relationship.many, relationship.one):
            if side not in model.tables:
                problems.append(
                    f"{relationship.name}: {side} is not a table in this model")
        if relationship.many == relationship.one:
            problems.append(f"{relationship.name}: relates a table to itself")
        if not relationship.on:
            problems.append(f"{relationship.name}: no join columns")
        key = (relationship.many, relationship.one)
        if key in seen:
            # Two ways to join the same pair means the planner has to choose,
            # and any choice it makes is arbitrary.
            problems.append(
                f"{relationship.name}: a second relationship between "
                f"{relationship.many} and {relationship.one}")
        seen.add(key)

        for many_column, one_column in relationship.on:
            table = model.tables.get(relationship.one)
            if table and table.primary_key and one_column not in table.primary_key:
                # Joining to a non key column on the one side is how a
                # relationship claiming to be many to one turns out not to be.
                problems.append(
                    f"{relationship.name}: joins to {relationship.one}."
                    f"{one_column}, which is not in its primary key "
                    f"({', '.join(table.primary_key)})")

    reachable = _connected(model)
    for name, table in model.tables.items():
        if name in reachable or not table.measures or table.standalone:
            continue
        # An unrelated fact is usually a relationship somebody forgot to write,
        # and occasionally it is on purpose. The model can say which with
        # `standalone = true`, and until it does this is a problem rather than
        # a note, because the two look identical from here.
        problems.append(
            f"{name}: related to nothing, and not marked standalone. Either "
            f"add the relationship or say the omission is deliberate.")

    return problems


def _connected(model: Model) -> set:
    if not model.relationships:
        return set()
    adjacency: dict = {}
    for relationship in model.relationships:
        adjacency.setdefault(relationship.many, set()).add(relationship.one)
        adjacency.setdefault(relationship.one, set()).add(relationship.many)
    start = next(iter(adjacency))
    seen = {start}
    queue = [start]
    while queue:
        node = queue.pop()
        for neighbour in adjacency.get(node, ()):
            if neighbour not in seen:
                seen.add(neighbour)
                queue.append(neighbour)
    return seen
