# Parquet fixtures

Small Parquet files written by pyarrow 27, for `gtx.parquet`'s tests. Their values are written
out in `pkg/parquet/parquet_tests.blood`.

| File              | What it holds                                                            |
|-------------------|--------------------------------------------------------------------------|
| `types.parquet`   | a column of each physical and logical type, with a null in each          |
| `codec-*.parquet` | the same three columns under each codec pyarrow writes                   |
| `v2.parquet`      | version 2 data pages, with nulls                                         |
| `delta.parquet`   | the `DELTA` encodings and `BYTE_STREAM_SPLIT`, without dictionaries      |
| `nested.parquet`  | lists (null, empty, of nulls, of lists), structs, maps, lists of structs |
| `pages.parquet`   | several row groups of several pages each, with a dictionary              |
| `int96.parquet`   | timestamps as `INT96`, as Spark and Impala wrote them                    |

`tools/fixtures/make_parquet_fixtures.py` builds them all:

```sh
uv run --with pyarrow python tools/fixtures/make_parquet_fixtures.py
```
