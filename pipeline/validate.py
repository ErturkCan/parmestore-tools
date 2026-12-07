"""Row-level validation against pipeline.schema.

Each rejected row is logged with its file, line number and reason, and kept so
it can be written to a rejects file. A missing column, or more rejected rows
than the allowed rate, stops the run with SchemaError.
"""

import csv
import logging
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .schema import TABLES, Column, Table

log = logging.getLogger(__name__)


class SchemaError(Exception):
    """The input cannot be trusted enough to load."""


@dataclass
class Reject:
    table: str
    line: int
    reason: str
    row: dict


@dataclass
class TableResult:
    table: Table
    rows: list[dict] = field(default_factory=list)
    rejects: list[Reject] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.rows) + len(self.rejects)


def parse_value(column: Column, raw: str | None):
    """Convert one raw CSV string. Raises ValueError with a readable reason."""
    if raw is None or raw.strip() == "":
        raise ValueError(f"{column.name} is missing")
    raw = raw.strip()
    if column.kind == "int":
        try:
            value = int(raw)
        except ValueError:
            raise ValueError(f"{column.name}={raw!r} is not an integer") from None
    elif column.kind == "float":
        try:
            value = float(raw)
        except ValueError:
            raise ValueError(f"{column.name}={raw!r} is not a number") from None
        if value != value or value in (float("inf"), float("-inf")):
            raise ValueError(f"{column.name}={raw!r} is not a finite number")
    elif column.kind == "date":
        try:
            value = date.fromisoformat(raw).isoformat()
        except ValueError:
            raise ValueError(f"{column.name}={raw!r} is not an ISO date") from None
    else:
        value = raw

    if column.choices is not None and value not in column.choices:
        raise ValueError(f"{column.name}={raw!r} is not one of {', '.join(column.choices)}")
    if column.min is not None and value < column.min:
        raise ValueError(f"{column.name}={raw!r} is below the minimum {column.min:g}")
    if column.max is not None and value > column.max:
        raise ValueError(f"{column.name}={raw!r} is above the maximum {column.max:g}")
    return value


def validate_rows(table: Table, raw_rows, parents: dict[str, set] | None = None) -> TableResult:
    """Validate an iterable of (line_number, dict) pairs for one table.

    parents maps "table.column" to the set of valid values in that parent column,
    used for the table's references.
    """
    parents = parents or {}
    result = TableResult(table)
    seen = {cols: set() for cols in table.unique}

    for line, raw in raw_rows:
        try:
            row = {c.name: parse_value(c, raw.get(c.name)) for c in table.columns}
            for column, parent_table, parent_column in table.references:
                valid = parents.get(f"{parent_table}.{parent_column}", set())
                if row[column] not in valid:
                    raise ValueError(f"{column}={row[column]!r} has no matching {parent_table}.{parent_column}")
            for cols in table.unique:
                key = tuple(row[c] for c in cols)
                if key in seen[cols]:
                    raise ValueError(f"duplicate {'/'.join(cols)} {'/'.join(map(str, key))}")
        except ValueError as exc:
            reject = Reject(table.name, line, str(exc), dict(raw))
            result.rejects.append(reject)
            log.warning("rejected %s line %d: %s", table.file, line, reject.reason)
            continue
        for cols in table.unique:
            seen[cols].add(tuple(row[c] for c in cols))
        result.rows.append(row)
    return result


def read_csv(table: Table, path: Path):
    """Yield (line_number, row) and fail loudly if expected columns are missing."""
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        missing = [c for c in table.column_names if c not in (reader.fieldnames or [])]
        if missing:
            raise SchemaError(f"{path} is missing column(s): {', '.join(missing)}")
        for row in reader:
            yield reader.line_num, row


def validate_dir(data_dir, max_reject_rate: float = 0.05) -> dict[str, TableResult]:
    """Validate all input files in dependency order (listings first)."""
    data_dir = Path(data_dir)
    results: dict[str, TableResult] = {}
    parents: dict[str, set] = {}
    for table in TABLES:
        path = data_dir / table.file
        if not path.exists():
            raise SchemaError(f"input file not found: {path}")
        result = validate_rows(table, read_csv(table, path), parents)
        results[table.name] = result
        for column in table.column_names:
            parents[f"{table.name}.{column}"] = {row[column] for row in result.rows}

        rate = len(result.rejects) / result.total if result.total else 0.0
        log.info("%s: %d rows valid, %d rejected (%.2f%%)", table.file, len(result.rows),
                 len(result.rejects), 100 * rate)
        if result.total == 0:
            raise SchemaError(f"{path} has no data rows")
        if rate > max_reject_rate:
            raise SchemaError(
                f"{path}: {len(result.rejects)} of {result.total} rows rejected, "
                f"above the allowed rate of {max_reject_rate:.0%}"
            )
    return results


def write_rejects(results: dict[str, TableResult], path) -> int:
    rejects = [r for result in results.values() for r in result.rejects]
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["table", "line", "reason", "row"])
        for r in rejects:
            writer.writerow([r.table, r.line, r.reason, "; ".join(f"{k}={v}" for k, v in r.row.items())])
    return len(rejects)
