"""Build the Parquet fixtures in tests/fixtures/parquet/, written by pyarrow.

Each file is small, and its values are written out in pkg/parquet/parquet_tests.blood:

    types.parquet       a column of each physical and logical type, with a null in each
    codec-*.parquet     the same three columns under each codec pyarrow writes
    v2.parquet          version 2 data pages, with nulls
    delta.parquet       the DELTA encodings and BYTE_STREAM_SPLIT, without dictionaries
    nested.parquet      lists (null, empty, of nulls, of lists), structs, maps, lists of structs
    pages.parquet       several row groups of several pages each, with a dictionary
    int96.parquet       timestamps as INT96, as Spark and Impala wrote them

Usage: uv run --with pyarrow python tools/fixtures/make_parquet_fixtures.py
"""

import datetime as dt
import decimal
import pathlib

import pyarrow as pa
import pyarrow.parquet as pq

ROOT = pathlib.Path(__file__).resolve().parents[2]
OUT = ROOT / "tests" / "fixtures" / "parquet"


def write(name: str, table: pa.Table, **options) -> None:
    pq.write_table(table, OUT / f"{name}.parquet", **options)


def types() -> None:
    utc = dt.timezone.utc
    t = pa.table({
        "b": pa.array([True, False, None, True]),
        "i8": pa.array([1, -2, None, 127], pa.int8()),
        "u8": pa.array([0, 255, None, 1], pa.uint8()),
        "i32": pa.array([1, -2147483648, None, 2147483647], pa.int32()),
        "u32": pa.array([0, 4294967295, None, 7], pa.uint32()),
        "i64": pa.array([1, -9223372036854775808, None, 9223372036854775807], pa.int64()),
        "u64": pa.array([0, 18446744073709551615, None, 1], pa.uint64()),
        "f32": pa.array([1.5, -0.25, None, float("inf")], pa.float32()),
        "f64": pa.array([1.5, float("nan"), None, -1e300], pa.float64()),
        "f16": pa.array([1.0, -2.0, None, 0.5], pa.float16()),
        "s": pa.array(["a", "", None, "héllo"]),
        "bin": pa.array([b"\x00\x01", b"", None, b"x"], pa.binary()),
        "fixed": pa.array([b"abc", b"def", None, b"ghi"], pa.binary(3)),
        "date": pa.array([dt.date(2020, 1, 2), dt.date(1969, 12, 31), None, dt.date(1970, 1, 1)]),
        "ts_ms": pa.array([dt.datetime(2020, 1, 2, 3, 4, 5, 678000, utc), None, None, dt.datetime(1970, 1, 1, tzinfo=utc)],
                          pa.timestamp("ms", "UTC")),
        "ts_us": pa.array([dt.datetime(2020, 1, 2, 3, 4, 5, 6), None, None, dt.datetime(1969, 12, 31, 23, 59, 59)],
                          pa.timestamp("us")),
        "ts_ns": pa.array([1577934245000000001, None, None, -1], pa.timestamp("ns", "UTC")),
        "time": pa.array([dt.time(3, 4, 5, 6), None, None, dt.time(0, 0)], pa.time64("us")),
        "dec": pa.array([decimal.Decimal("1.25"), decimal.Decimal("-0.01"), None, decimal.Decimal("12345678.90")],
                        pa.decimal128(10, 2)),
        "dict": pa.array(["x", "y", "x", None]).dictionary_encode(),
        "json": pa.array(['{"a":1}', "[]", None, "null"], pa.json_()),
        "uuid": pa.array([bytes(range(16)), b"\xff" * 16, None, b"\x00" * 16], pa.uuid()),
    })
    write("types", t, store_schema=False)


def codecs() -> None:
    t = pa.table({
        "n": pa.array([i * 7 - 50 for i in range(200)], pa.int64()),
        "s": pa.array([None if i % 9 == 0 else f"row {i % 13}" for i in range(200)]),
        "x": pa.array([i / 4 for i in range(200)]),
    })
    for codec in ["none", "snappy", "gzip", "brotli", "lz4", "zstd"]:
        write(f"codec-{codec}", t, compression=codec, store_schema=False)


def v2() -> None:
    t = pa.table({
        "n": pa.array([None if i % 4 == 1 else i for i in range(50)], pa.int32()),
        "s": pa.array([None if i % 5 == 2 else f"v{i % 3}" for i in range(50)]),
        "l": pa.array([None if i % 6 == 0 else [i, i + 1][: i % 3] for i in range(50)], pa.list_(pa.int64())),
    })
    write("v2", t, data_page_version="2.0", compression="zstd", store_schema=False)


def delta() -> None:
    n = 300
    t = pa.table({
        "i32": pa.array([(i * 37) % 1000 - 500 if i % 11 else None for i in range(n)], pa.int32()),
        "i64": pa.array([i * i * 1000003 - 2**40 for i in range(n)], pa.int64()),
        "s": pa.array([f"prefix-{i // 7}-{i}" if i % 13 else None for i in range(n)]),
        "t": pa.array([f"{'ab' * (i % 5)}{i}" for i in range(n)]),
        "f": pa.array([i * 0.5 - 7 for i in range(n)]),
        "g": pa.array([i * 0.25 for i in range(n)], pa.float32()),
        "k": pa.array([i * 3 - 100 for i in range(n)], pa.int32()),
    })
    write("delta", t, use_dictionary=False, store_schema=False, compression="none", column_encoding={
        "i32": "DELTA_BINARY_PACKED",
        "i64": "DELTA_BINARY_PACKED",
        "s": "DELTA_LENGTH_BYTE_ARRAY",
        "t": "DELTA_BYTE_ARRAY",
        "f": "BYTE_STREAM_SPLIT",
        "g": "BYTE_STREAM_SPLIT",
        "k": "BYTE_STREAM_SPLIT",
    })


def nested() -> None:
    point = pa.struct([("x", pa.float64()), ("y", pa.float64())])
    t = pa.table({
        "id": pa.array([1, 2, 3, 4, 5], pa.int32()),
        "l": pa.array([[1, 2], [], None, [None, 4], [5]], pa.list_(pa.int64())),
        "ll": pa.array([[["a"], [], ["b", "c"]], None, [[None]], [], [["d"]]], pa.list_(pa.list_(pa.string()))),
        "st": pa.array([{"a": 1, "b": "x"}, None, {"a": None, "b": "y"}, {"a": 4, "b": None}, {"a": 5, "b": "z"}],
                       pa.struct([("a", pa.int32()), ("b", pa.string())])),
        "m": pa.array([[("k", 1)], [], None, [("a", 2), ("b", None)], [("z", 9)]], pa.map_(pa.string(), pa.int64())),
        "ls": pa.array([[{"x": 1.0, "y": 2.0}], None, [], [{"x": 3.0, "y": 4.0}, None], [{"x": None, "y": 6.0}]],
                       pa.list_(point)),
    })
    write("nested", t, store_schema=False)


def pages() -> None:
    n = 2500
    t = pa.table({
        "n": pa.array([None if i % 17 == 3 else i for i in range(n)], pa.int64()),
        "s": pa.array([f"name {i % 40}" for i in range(n)]),
        "l": pa.array([[i] * (i % 3) for i in range(n)], pa.list_(pa.int32())),
    })
    write("pages", t, row_group_size=1000, data_page_size=512, write_batch_size=100, store_schema=False)


def int96() -> None:
    t = pa.table({
        "t": pa.array([dt.datetime(2020, 1, 2, 3, 4, 5, 6), None, dt.datetime(1960, 1, 1)], pa.timestamp("us")),
    })
    write("int96", t, use_deprecated_int96_timestamps=True, store_schema=False)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    types()
    codecs()
    v2()
    delta()
    nested()
    pages()
    int96()
    for f in sorted(OUT.glob("*.parquet")):
        print(f.relative_to(ROOT), f.stat().st_size)


if __name__ == "__main__":
    main()
