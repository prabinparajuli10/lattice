"""Planning a query so that it cannot fan out.

The rule the whole planner rests on is short. A join from the many side to the
one side cannot duplicate rows. A join in the other direction can. So the
planner only ever traverses `many` to `one`, and when a question needs a
traversal the other way it says so instead of guessing.

That single rule removes the fan trap. What it does not remove is the chasm
trap, where two facts at different grains are both wanted on one chart. The
answer there is not a better join, it is not joining: each fact is aggregated on
its own to the dimensions asked for, and the two aggregates are lined up
afterwards. A row in one and not the other survives, which is why the join
between them is a full outer one.

Everything Sigma lets a business user do in the workbook UI is available here,
except joining a fact to a fact, which is the thing that produces a confident
wrong number.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .model import Dimension, Measure, Model, Table


class PlanError(ValueError):
    def __init__(self, message: str, suggestion: str = ""):
        super().__init__(message)
        self.message = message
        self.suggestion = suggestion


@dataclass
class Filter:
    dimension: str
    op: str
    value: object

    def sql(self, expression: str) -> str:
        op = self.op.lower()
        if op == "in":
            values = ", ".join(_literal(v) for v in self.value)
            return f"{expression} IN ({values})"
        if op == "not in":
            # Deliberately spelled out. `NOT IN` on a column that can be NULL
            # silently returns nothing, and `<>` silently drops the NULL rows.
            # Both are the single most common cause of two dashboards
            # disagreeing, so the generated SQL is explicit about NULLs.
            values = ", ".join(_literal(v) for v in self.value)
            return f"({expression} IS NULL OR {expression} NOT IN ({values}))"
        if op == "is null":
            return f"{expression} IS NULL"
        if op == "is not null":
            return f"{expression} IS NOT NULL"
        if op == "<>":
            return f"({expression} IS NULL OR {expression} <> {_literal(self.value)})"
        return f"{expression} {self.op} {_literal(self.value)}"


@dataclass
class Query:
    measures: list = field(default_factory=list)
    dimensions: list = field(default_factory=list)
    filters: list = field(default_factory=list)
    order_by: list = field(default_factory=list)
    limit: int = 0


@dataclass
class Hop:
    relationship: object
    from_table: str
    to_table: str


@dataclass
class FactPlan:
    """One fact, aggregated on its own to the requested dimensions."""
    table: Table
    alias: str
    measures: list = field(default_factory=list)          # Measure
    joins: list = field(default_factory=list)             # Hop
    dimension_sql: dict = field(default_factory=dict)     # output name -> sql
    filters: list = field(default_factory=list)
    aliases: dict = field(default_factory=dict)           # table name -> alias
    conformed: dict = field(default_factory=dict)         # output name -> own dim ref

    @property
    def cte_name(self) -> str:
        return f"agg_{self.table.name}"


@dataclass
class Plan:
    query: Query
    facts: list = field(default_factory=list)             # FactPlan
    dimension_names: list = field(default_factory=list)
    notes: list = field(default_factory=list)

    @property
    def single_fact(self) -> bool:
        return len(self.facts) == 1


# ---------------------------------------------------------------------------


def reachable(model: Model, start: str) -> dict:
    """Tables reachable from `start` without ever fanning out.

    Breadth first over `many` to `one` edges only. If a table turns out to be
    reachable by two different routes the planner stops rather than picking one,
    because the two routes can mean different things and picking is guessing.
    """
    paths: dict = {start: []}
    queue = [start]
    ambiguous: set = set()
    while queue:
        current = queue.pop(0)
        for relationship in model.relationships_from(current):
            target = relationship.one
            hop = Hop(relationship, current, target)
            if target in paths:
                if paths[target] != paths[current] + [hop]:
                    ambiguous.add(target)
                continue
            paths[target] = paths[current] + [hop]
            queue.append(target)
    for name in ambiguous:
        paths.pop(name, None)
    return paths


def plan(model: Model, query: Query) -> Plan:
    if not query.measures:
        raise PlanError("a query needs at least one measure")

    result = Plan(query=query)

    # Which fact does each measure come from.
    by_table: dict = {}
    for ref in query.measures:
        table, measure = model.resolve_measure(ref)
        by_table.setdefault(table.name, []).append(measure)

    # Resolve the requested dimensions once, so every fact aggregates to the
    # same column names and the aggregates line up afterwards.
    wanted: list = []
    for ref in query.dimensions:
        table, dimension = model.resolve_dimension(ref)
        wanted.append((table, dimension))
        result.dimension_names.append(dimension.name)

    for table_name, measures in by_table.items():
        fact = _plan_fact(model, model.table(table_name), measures, wanted, query)
        result.facts.append(fact)

    if len(result.facts) > 1:
        names = ", ".join(f.table.name for f in result.facts)
        result.notes.append(
            f"{len(result.facts)} facts ({names}) aggregated separately and "
            f"lined up on {', '.join(result.dimension_names) or 'nothing'}. "
            f"Joining them directly would multiply both sides.")
        if not query.dimensions:
            result.notes.append(
                "with no dimensions the two aggregates are single rows, so the "
                "join is a cross join of one row by one row, which is fine")

    return result


def _plan_fact(model: Model, table: Table, measures: list, wanted: list,
               query: Query) -> FactPlan:
    fact = FactPlan(table=table, alias=_alias(table.name), measures=measures)
    fact.aliases[table.name] = fact.alias
    paths = reachable(model, table.name)

    needed_tables: dict = {}

    for dimension_table, dimension in wanted:
        if dimension_table.name in paths:
            needed_tables[dimension_table.name] = paths[dimension_table.name]
            fact.dimension_sql[dimension.name] = (dimension_table, dimension)
            continue

        # Not reachable without fanning. Is there a conformed dimension on this
        # fact, or on something this fact can reach, that means the same thing?
        conformed = _find_conformed(model, paths, dimension)
        if conformed is not None:
            owner, own_dimension = conformed
            needed_tables.setdefault(owner.name, paths.get(owner.name, []))
            fact.dimension_sql[dimension.name] = (owner, own_dimension)
            fact.conformed[dimension.name] = own_dimension.ref
            continue

        raise PlanError(
            f"{table.name} cannot be broken down by {dimension.ref}",
            _explain_unreachable(model, table, dimension_table, dimension))

    for hops in needed_tables.values():
        for hop in hops:
            if hop not in fact.joins:
                fact.joins.append(hop)
            fact.aliases.setdefault(hop.to_table, _alias(hop.to_table))

    for f in query.filters:
        filter_table, filter_dimension = model.resolve_dimension(f.dimension)
        if filter_table.name in paths:
            for hop in paths[filter_table.name]:
                if hop not in fact.joins:
                    fact.joins.append(hop)
                fact.aliases.setdefault(hop.to_table, _alias(hop.to_table))
            fact.filters.append((filter_table, filter_dimension, f))
            continue

        conformed = _find_conformed(model, paths, filter_dimension)
        if conformed is not None:
            owner, own_dimension = conformed
            fact.filters.append((owner, own_dimension, f))
            continue

        raise PlanError(
            f"{table.name} cannot be filtered by {filter_dimension.ref}",
            f"There is no path from {table.name} to {filter_table.name} that "
            f"does not duplicate rows, and no conformed dimension standing in "
            f"for it. Either drop the filter or drop the measures from "
            f"{table.name}.")

    return fact


def _find_conformed(model: Model, paths: dict, dimension: Dimension):
    """A dimension on a reachable table that is declared to mean the same thing."""
    target = dimension.ref
    for table_name in paths:
        table = model.table(table_name)
        for own in table.dimensions.values():
            if own.conforms_to == target:
                return table, own
            # Conformance is symmetric, and only one side of a pair usually
            # bothers to declare it.
            if dimension.conforms_to == own.ref:
                return table, own
    return None


def _explain_unreachable(model: Model, fact: Table, dimension_table: Table,
                         dimension: Dimension) -> str:
    """Why the answer is no, in terms of the data rather than the graph.

    Two different refusals wearing one word. Either the dimension sits below the
    fact's grain, which is a real relationship pointing the wrong way, or the
    two are not related at all. Telling somebody the second is the first sends
    them looking for a join that was never there, so the disconnected case is
    tested for first.
    """
    if not _connected(model, fact.name, dimension_table.name):
        return (f"There is no relationship between {fact.name} and "
                f"{dimension_table.name}, in either direction, so there is no "
                f"honest way to split a {fact.name} measure by "
                f"{dimension.name}. If the two line up on a column that means "
                f"the same thing on both sides, declare it with conforms_to "
                f"rather than joining them.")

    backwards = [r for r in model.relationships
                 if r.one == fact.name and r.many == dimension_table.name]
    if backwards:
        return (f"{dimension.name} is below the grain of {fact.name}. "
                f"{dimension_table.name} has many rows per {fact.name} row, so "
                f"reaching it would repeat every {fact.name} row and every "
                f"measure taken from it. {fact.grain or fact.name} sits above "
                f"{dimension_table.grain or dimension_table.name}.")

    chain = [r.many for r in model.relationships if r.one == dimension_table.name]
    return (f"{dimension.name} is below the grain of {fact.name}. It lives on "
            f"{dimension_table.name}, which is only reached through "
            f"{', '.join(sorted(set(chain)))}, and going that way duplicates "
            f"every {fact.name} row. Ask for a measure from {chain[0]} instead, "
            f"or add a conforms_to.")


def _connected(model: Model, left: str, right: str) -> bool:
    """Is there any path at all between two tables, in either direction?"""
    adjacency: dict = {}
    for relationship in model.relationships:
        adjacency.setdefault(relationship.many, set()).add(relationship.one)
        adjacency.setdefault(relationship.one, set()).add(relationship.many)
    seen = {left}
    queue = [left]
    while queue:
        node = queue.pop()
        if node == right:
            return True
        for neighbour in adjacency.get(node, ()):
            if neighbour not in seen:
                seen.add(neighbour)
                queue.append(neighbour)
    return right in seen


def _alias(table_name: str) -> str:
    parts = table_name.split("_")
    if len(parts) > 1:
        return "".join(p[0] for p in parts) + "_" + parts[-1][:3]
    return table_name[:3]


def _literal(value) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        return str(value)
    escaped = str(value).replace("'", "''")
    return f"'{escaped}'"
