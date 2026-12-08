"""Compare values of a combined read against each input version using corpus equality."""

from __future__ import annotations

from typing import Any

import pyarrow as pa

from tabular_evolution.values import flatten, same

HALF_VALUE_OUTCOMES = ("same", "changed", "nulled", "absent_null", "absent_non_null")
_UNCHANGED_PAIRS = frozenset(
    {
        ("same", "same"),
        ("absent_null", "same"),
        ("same", "absent_null"),
        ("absent_null", "absent_null"),
    }
)


def _all_null(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, list):
        return all(_all_null(item) for item in value)
    return False


def _only_nulled(actual: Any, expected: Any) -> bool:
    if same(actual, expected):
        return True
    if expected is not None and actual is None:
        return True
    if isinstance(actual, list) and isinstance(expected, list) and len(actual) == len(expected):
        return all(_only_nulled(a, b) for a, b in zip(actual, expected, strict=True))
    return False


def _classify_half(actual: list[Any], expected: list[Any] | None) -> str:
    if expected is None:
        return "absent_null" if all(_all_null(value) for value in actual) else "absent_non_null"
    if all(same(a, b) for a, b in zip(actual, expected, strict=True)):
        return "same"
    if all(_only_nulled(a, b) for a, b in zip(actual, expected, strict=True)):
        return "nulled"
    return "changed"


def compare_combined_values(
    result: pa.Table,
    input_tables: list[pa.Table],
    input_versions: list[str],
    from_version: str,
    to_version: str,
) -> dict[str, dict[str, str]]:
    """Classify per-path value changes in a two-version combined read.

    Returns ``{path: {"from": outcome, "to": outcome}}`` sorted by path for
    every path where either half differs from its source values or is filled
    with non-null values despite being absent from that source.
    """
    if len(input_tables) != 2 or len(input_versions) != 2:
        raise ValueError("combined value comparison requires exactly two inputs")
    first_rows, second_rows = input_tables[0].num_rows, input_tables[1].num_rows
    if result.num_rows != first_rows + second_rows:
        raise AssertionError(f"combined read row count {result.num_rows} != sum of inputs {first_rows} + {second_rows}")

    flat_result = flatten(result)
    flat_first = flatten(input_tables[0])
    flat_second = flatten(input_tables[1])

    outcomes: dict[str, dict[str, str]] = {}
    for path in sorted(flat_result):
        if (
            path.endswith("[]")
            and path not in flat_first
            and path not in flat_second
            and (f"{path}.key" in flat_first or f"{path}.key" in flat_second)
        ):
            # An engine that materializes Arrow map as list<struct<key, value>>
            # adds a synthetic struct-validity path at <col>[]. The map length
            # is already compared at <col> and entries at <col>[].key/.value.
            continue
        values = flat_result[path]
        first_outcome = _classify_half(values[:first_rows], flat_first.get(path))
        second_outcome = _classify_half(values[first_rows:], flat_second.get(path))
        if input_versions == [from_version, to_version]:
            pair = (first_outcome, second_outcome)
        elif input_versions == [to_version, from_version]:
            pair = (second_outcome, first_outcome)
        else:
            raise ValueError(f"inputs {input_versions} do not match ({from_version}, {to_version})")
        if pair not in _UNCHANGED_PAIRS:
            outcomes[path] = {"from": pair[0], "to": pair[1]}
    return outcomes
