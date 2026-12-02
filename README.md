# Sheet Map Contract

Normalize a fictional small-business CSV only after a human declares the mapping. Preserve text IDs, choose date order explicitly, and put the source location next to each typed value. Python 3.10+, standard library only; no network and no account.

```sh
python sheet_map.py demo.csv mapping.json --source-id demo-ledger
python -m unittest -v
```

In the example, invoice `0007`, line `01`, date `04/05/2026`, and CNY `1900` minor units stay distinct from invoice `0008` with USD `1900`. The selected date order yields `2026-05-04`. The next line of invoice `0007` uses a negative amount and a multiline CSV comment. It points to data record 3, physical lines 3–4, and the actual input column. The unmapped comment's content is not included.

## Review lifecycle

1. Inspect the original headers and the source's declared date and money formats. For spreadsheet sources, export as UTF-8 CSV with identifier columns already stored as text. No tool can reconstruct zeros that were erased during export.
2. Record a non-personal `review_ref`, choose `iso`, `dmy_slash`, or `mdy_slash` under `date_format`, and explicitly assign exact case-sensitive header aliases for all five canonical fields. If changing the mapping, record a different review reference.
3. Run offline against the fixed source file. Check representative records against the original. When retaining the report, keep its source and mapping hashes with it; the hashes prove which bytes/configuration were used, not that the source is correct or the review authentic.
4. Treat exit code 2 as a rejected batch. Correct or resupply the source and rerun; no partial rows are printed. A successful run exits 0 and writes a JSON version 1 report to standard output.

## Input contract

Comma-delimited CSV with one header row, UTF-8 with optional BOM; extra columns are ignored. Bounds are 3,000,000 bytes per file, 128 source columns, and 10,000 data rows. Header names must be nonblank, unique and exact; repeated aliases, reused aliases, missing mappings and simultaneous matches are rejected. Ragged rows and blank records are rejected. `mapping.json` illustrates the entire contract.

- `document_id`, `line_id`: opaque text identifiers, 1–64 ASCII letters, digits, or `._-`, starting with a letter or digit. Leading zeros are significant. Each pair is unique **within this source**. For cross-source joins, also retain the source scope.
- `date`: real calendar date in the selected format with two-digit day/month and four-digit year. A timestamp, Excel serial, or ambiguous unconfigured date is not auto-converted.
- `currency`: three uppercase ASCII letters, a syntactic check only. No currency registry, conversion, or assumption about the scale of every currency.
- `amount_minor`: signed integer in source currency's minor units, no whitespace, separators, floats, currency symbols or leading zeros. Magnitude is at most 999,999,999,999,999. `-0` is rejected; use `0`.

Output `rows` each contain `values` with the five typed fields and `provenance` indexed by field. Provenance gives 1-based source CSV `record` (including the header), `line_start`, `line_end`, `column`, and exact `header`. The envelope contains `source_id`, `source_sha256`, `review_ref`, `mapping_sha256`, `grain`, and `version`. `mapping_sha256` is the SHA-256 of compact, sorted-key, ASCII JSON serialization of the validated map, not the raw map file. Invalid JSON and duplicate JSON keys are rejected before mapping.

`map_sheet(source_bytes, mapping_dict, source_id)` supports ingestion into other Python tools. It raises `ValueError` for invalid inputs.

## Evidence and limitations

A bundled regression compares against the literal ID coercion `str(int(id))`, which loses leading zeros. This does not compare against smart inference or another platform. [Frictionless Table Schema](https://specs.frictionlessdata.io/table-schema/) also describes typed fields and primary keys; this project neither implements that standard nor benchmarks it. Its narrow addition is a reviewed alias map and exact original CSV locations for the mapped report.

This is an independent fictional-data inspection aid, not a financial decision tool or a contest submission. It does not reconcile multiple ledgers, verify the mapping reviewer, validate currency eligibility, compute credit or risk scores, or provide financial guidance. Run only on data you are authorized to handle; selected values and mapped headers are emitted. Demo input is synthetic.

MIT · walker512
