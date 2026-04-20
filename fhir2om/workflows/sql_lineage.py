from __future__ import annotations

from collections import defaultdict

from sqlglot import exp, parse_one


def _collect_table_aliases(expression: exp.Expression) -> dict[str, str]:
    aliases: dict[str, str] = {}
    for table in expression.find_all(exp.Table):
        if not table.name:
            continue
        alias = table.alias_or_name
        aliases[alias] = table.name
    return aliases


def _collect_source_columns(expression: exp.Expression, table_aliases: dict[str, str]) -> dict[str, set[str]]:
    upstream_by_table: dict[str, set[str]] = defaultdict(set)
    for column in expression.find_all(exp.Column):
        table_alias = column.table
        column_name = column.name
        if not table_alias or not column_name:
            continue
        source_table = table_aliases.get(table_alias)
        if source_table:
            upstream_by_table[source_table].add(column_name)
    return upstream_by_table


def build_sql_view_column_lineage(
    sql_text: str,
    service_name: str,
    database_name: str,
    schema_name: str,
    target_table_name: str,
) -> dict[str, list[dict]]:
    expression = parse_one(sql_text, read="postgres")
    select = expression.find(exp.Select)
    if not select:
        return {}

    table_aliases = _collect_table_aliases(expression)
    target_fqn = f"{service_name}.{database_name}.{schema_name}.{target_table_name}"
    lineage_by_upstream: dict[str, list[dict]] = defaultdict(list)

    for projection in select.expressions:
        target_column = projection.alias_or_name
        if not target_column:
            continue

        upstream_columns = _collect_source_columns(projection, table_aliases)
        for source_table, source_columns in upstream_columns.items():
            upstream_fqn = f"{service_name}.{database_name}.{schema_name}.{source_table}"
            lineage_by_upstream[upstream_fqn].append(
                {
                    "fromColumns": [
                        f"{upstream_fqn}.{column_name}" for column_name in sorted(source_columns)
                    ],
                    "toColumn": f"{target_fqn}.{target_column}",
                }
            )

    return dict(lineage_by_upstream)
