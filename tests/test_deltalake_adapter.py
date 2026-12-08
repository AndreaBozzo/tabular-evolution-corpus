"""The Delta adapter reports three real write modes and leaves no table files."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

import pyarrow.parquet as pq
import pytest

deltalake = pytest.importorskip("deltalake")

from conftest import ROOT

from adapters import deltalake_adapter
from adapters.runner import CorpusIdentity, observe


def test_additive_change_distinguishes_append_merge_and_overwrite() -> None:
    records = observe(
        ROOT, deltalake_adapter.DeltaLakeAdapter(), CorpusIdentity("0.2.0", "0" * 40), ["add_nullable_int64_column"]
    )
    by_mode = {record["mode"]: record for record in records if record["inputs"] == ["v0", "v1"]}
    assert by_mode["default"]["status"] == "error"
    assert by_mode["merge"]["status"] == "success"
    assert by_mode["merge"]["row_count"] == 12
    assert {field["name"] for field in by_mode["merge"]["result_schema"]} == {"id", "name", "loyalty_points"}
    assert by_mode["overwrite"]["status"] == "success"
    assert by_mode["overwrite"]["row_count"] == 6
    assert by_mode["merge"]["result_schema"][0]["native_type"] == 'PrimitiveType("long")'


def test_each_call_cleans_up_its_temporary_table(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def temporary_table(prefix: str) -> TemporaryDirectory[str]:
        return TemporaryDirectory(prefix=prefix, dir=tmp_path)

    monkeypatch.setattr(deltalake_adapter, "TemporaryDirectory", temporary_table)
    observe(
        ROOT, deltalake_adapter.DeltaLakeAdapter(), CorpusIdentity("0.2.0", "0" * 40), ["add_nullable_int64_column"]
    )
    assert list(tmp_path.iterdir()) == []


def test_cast_and_case_collision_errors_come_from_delta_rs(tmp_path: Path) -> None:
    from deltalake import write_deltalake
    from deltalake.exceptions import SchemaMismatchError

    cast_location = tmp_path / "cast_table"
    write_deltalake(cast_location, pq.read_table(ROOT / "fixtures/int64_to_float64/v0.parquet"))
    with pytest.raises(SchemaMismatchError, match="Cannot cast field measurement from Float64 to Int64"):
        write_deltalake(cast_location, pq.read_table(ROOT / "fixtures/int64_to_float64/v1.parquet"), mode="append")

    case_location = tmp_path / "case_table"
    write_deltalake(case_location, pq.read_table(ROOT / "fixtures/rename_case_only/v0.parquet"))
    with pytest.raises(Exception, match="Duplicate field name") as error:
        write_deltalake(
            case_location,
            pq.read_table(ROOT / "fixtures/rename_case_only/v1.parquet"),
            mode="append",
            schema_mode="merge",
        )
    assert type(error.value).__module__ == "builtins"
