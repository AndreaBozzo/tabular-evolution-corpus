"""Combined-read value comparison against the corpus value equality rules."""

from __future__ import annotations

from decimal import Decimal

import pyarrow as pa
import pytest

from adapters.value_outcomes import compare_combined_values


def test_identical_values_produce_empty_outcomes() -> None:
    v0 = pa.table({"id": [1, 2], "x": [10, 20]})
    v1 = pa.table({"id": [3, 4], "x": [30, 40]})
    combined = pa.table({"id": [1, 2, 3, 4], "x": [10, 20, 30, 40]})
    assert compare_combined_values(combined, [v0, v1], ["v0", "v1"], "v0", "v1") == {}


def test_decimal_scale_truncation_is_recorded_as_changed() -> None:
    v0 = pa.table({"id": [1], "price": pa.array([Decimal("12.34")], pa.decimal128(9, 2))})
    v1 = pa.table({"id": [2], "price": pa.array([Decimal("12.3456")], pa.decimal128(9, 4))})
    # Positional cast to DECIMAL(9, 2) truncates v1's scale-4 value.
    combined = pa.table({"id": [1, 2], "price": pa.array([Decimal("12.34"), Decimal("12.34")], pa.decimal128(9, 2))})
    assert compare_combined_values(combined, [v0, v1], ["v0", "v1"], "v0", "v1") == {
        "price": {"from": "same", "to": "changed"}
    }


def test_reversed_input_order_maps_outcomes_back_to_from_and_to() -> None:
    v0 = pa.table({"id": [1], "price": pa.array([Decimal("12.34")], pa.decimal128(9, 2))})
    v1 = pa.table({"id": [2], "price": pa.array([Decimal("12.3456")], pa.decimal128(9, 4))})
    combined = pa.table({"id": [2, 1], "price": pa.array([Decimal("12.34"), Decimal("12.34")], pa.decimal128(9, 2))})
    assert compare_combined_values(combined, [v1, v0], ["v1", "v0"], "v0", "v1") == {
        "price": {"from": "same", "to": "changed"}
    }


def test_float_precision_loss_above_two_to_the_53_is_changed() -> None:
    v0 = pa.table({"x": pa.array([2**53 + 1], pa.int64())})
    v1 = pa.table({"x": pa.array([1.5], pa.float64())})
    combined = pa.table({"x": pa.array([float(2**53 + 1), 1.5], pa.float64())})
    assert compare_combined_values(combined, [v0, v1], ["v0", "v1"], "v0", "v1") == {
        "x": {"from": "changed", "to": "same"}
    }


def test_nulled_distinguishes_all_changed_values_turning_null() -> None:
    v0 = pa.table({"x": [1, 2]})
    v1 = pa.table({"x": [3, None]})
    combined = pa.table({"x": pa.array([None, None, 3, None], pa.int64())})
    assert compare_combined_values(combined, [v0, v1], ["v0", "v1"], "v0", "v1") == {
        "x": {"from": "nulled", "to": "same"}
    }


def test_absent_null_is_omitted_while_absent_non_null_is_recorded() -> None:
    v0 = pa.table({"id": [1, 2]})
    v1 = pa.table({"id": [3, 4], "extra": ["a", "b"]})
    null_padded = pa.table({"id": [1, 2, 3, 4], "extra": [None, None, "a", "b"]})
    assert compare_combined_values(null_padded, [v0, v1], ["v0", "v1"], "v0", "v1") == {}

    filled = pa.table({"id": [1, 2, 3, 4], "extra": ["?", None, "a", "b"]})
    assert compare_combined_values(filled, [v0, v1], ["v0", "v1"], "v0", "v1") == {
        "extra": {"from": "absent_non_null", "to": "same"}
    }


def test_nested_list_of_struct_null_padding_uses_nested_nulls() -> None:
    item_v0 = pa.struct([("sku", pa.string()), ("qty", pa.int32())])
    item_v1 = pa.struct([("sku", pa.string()), ("qty", pa.int32()), ("discount", pa.float64())])
    v0 = pa.table({"items": pa.array([[{"sku": "a", "qty": 1}], []], pa.list_(item_v0))})
    v1 = pa.table({"items": pa.array([[{"sku": "b", "qty": 2, "discount": 0.5}]], pa.list_(item_v1))})
    combined_null_padded = pa.table(
        {
            "items": pa.array(
                [[{"sku": "a", "qty": 1, "discount": None}], [], [{"sku": "b", "qty": 2, "discount": 0.5}]],
                pa.list_(item_v1),
            )
        }
    )
    assert compare_combined_values(combined_null_padded, [v0, v1], ["v0", "v1"], "v0", "v1") == {}

    combined_filled = pa.table(
        {
            "items": pa.array(
                [[{"sku": "a", "qty": 1, "discount": 0.0}], [], [{"sku": "b", "qty": 2, "discount": 0.5}]],
                pa.list_(item_v1),
            )
        }
    )
    assert compare_combined_values(combined_filled, [v0, v1], ["v0", "v1"], "v0", "v1") == {
        "items[].discount": {"from": "absent_non_null", "to": "same"}
    }


def test_map_materialized_as_list_of_struct_ignores_synthetic_validity_path() -> None:
    v0 = pa.table({"m": pa.array([[("a", 1)], None], pa.map_(pa.string(), pa.int32()))})
    v1 = pa.table({"m": pa.array([[("b", 2**40)]], pa.map_(pa.string(), pa.int64()))})
    entry = pa.struct([("key", pa.string()), ("value", pa.int64())])
    combined = pa.table(
        {"m": pa.array([[{"key": "a", "value": 1}], None, [{"key": "b", "value": 2**40}]], pa.list_(entry))}
    )
    assert compare_combined_values(combined, [v0, v1], ["v0", "v1"], "v0", "v1") == {}


def test_row_count_mismatch_raises() -> None:
    v0 = pa.table({"id": [1, 2]})
    v1 = pa.table({"id": [3]})
    with pytest.raises(AssertionError, match="row count"):
        compare_combined_values(pa.table({"id": [1, 2]}), [v0, v1], ["v0", "v1"], "v0", "v1")
