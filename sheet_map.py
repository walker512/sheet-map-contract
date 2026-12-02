"""Apply a reviewed CSV-to-ledger field map without guessing data types."""
import argparse
import csv
from datetime import datetime
from hashlib import sha256
import io
import json
from pathlib import Path
import re
import sys

FIELDS = ("document_id", "line_id", "date", "currency", "amount_minor")
FORMATS = {"iso": (r"[0-9]{4}-[0-9]{2}-[0-9]{2}", "%Y-%m-%d"),
           "dmy_slash": (r"[0-9]{2}/[0-9]{2}/[0-9]{4}", "%d/%m/%Y"),
           "mdy_slash": (r"[0-9]{2}/[0-9]{2}/[0-9]{4}", "%m/%d/%Y")}
MAX_BYTES = 3_000_000
MAX_ROWS = 10_000


def unique_pairs(items):
    output = {}
    for key, value in items:
        if key in output:
            raise ValueError(f"duplicate JSON key: {key}")
        output[key] = value
    return output


def _read(path):
    with Path(path).open("rb") as handle:
        raw = handle.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError(f"input exceeds {MAX_BYTES} bytes")
    return raw


def _configuration(mapping):
    if not isinstance(mapping, dict) or set(mapping) != {"version", "review_ref", "fields", "date_format"}:
        raise ValueError("mapping requires exactly version, review_ref, fields and date_format")
    if type(mapping["version"]) is not int or mapping["version"] != 1:
        raise ValueError("unsupported mapping version")
    review = mapping["review_ref"]
    if not isinstance(review, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", review):
        raise ValueError("review_ref must be an opaque identifier")
    fmt = mapping["date_format"]
    if not isinstance(fmt, str) or fmt not in FORMATS:
        raise ValueError("choose a supported explicit date_format")
    fields = mapping["fields"]
    if not isinstance(fields, dict) or set(fields) != set(FIELDS):
        raise ValueError("mapping must cover the exact canonical fields")
    for field, aliases in fields.items():
        if not isinstance(aliases, list) or not (1 <= len(aliases) <= 16) or any(
            not isinstance(alias, str) or not alias or alias != alias.strip() or "\x00" in alias or len(alias) > 128
            for alias in aliases
        ):
            raise ValueError(f"{field}: supply 1–16 exact header aliases")
        if len(set(aliases)) != len(aliases):
            raise ValueError(f"{field}: duplicate alias")
    all_aliases = [alias for aliases in fields.values() for alias in aliases]
    if len(all_aliases) != len(set(all_aliases)):
        raise ValueError("same alias assigned to more than one canonical field")
    return fields, fmt, review


def _typed(field, raw, syntax):
    if field in ("document_id", "line_id"):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", raw):
            raise ValueError("expected opaque text ID")
        return raw
    if field == "date":
        regex, fmt = FORMATS[syntax]
        if not re.fullmatch(regex, raw):
            raise ValueError(f"expected explicit {syntax} date syntax")
        try:
            return datetime.strptime(raw, fmt).date().isoformat()
        except ValueError as error:
            raise ValueError("invalid calendar date") from error
    if field == "currency":
        if not re.fullmatch(r"[A-Z]{3}", raw):
            raise ValueError("expected three uppercase currency letters; no registry or FX")
        return raw
    if not re.fullmatch(r"-?(0|[1-9][0-9]{0,14})", raw) or raw == "-0":
        raise ValueError("expected canonical signed integer minor units, at most 15 digits")
    return int(raw)


def map_sheet(raw, mapping, source_id):
    """Return normalized rows or raise ValueError; never return partial results."""
    if not isinstance(raw, bytes) or len(raw) > MAX_BYTES:
        raise ValueError(f"expected at most {MAX_BYTES} source bytes")
    if not isinstance(source_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", source_id):
        raise ValueError("source_id must be an opaque identifier")
    fields, syntax, review = _configuration(mapping)
    reader = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    try:
        header = next(reader, None)
        if not header or len(header) > 128 or any(not item or item != item.strip() or "\x00" in item for item in header):
            raise ValueError("header must contain 1–128 nonblank exact column names")
        if len(set(header)) != len(header):
            raise ValueError("duplicate CSV header")
        chosen = {}
        for field in FIELDS:
            hits = [alias for alias in fields[field] if alias in header]
            if len(hits) != 1:
                raise ValueError(f"{field}: expected one matching header, found {len(hits)}")
            chosen[field] = header.index(hits[0])
        rows = []
        seen = {}
        while True:
            start_line = reader.line_num + 1
            cells = next(reader, None)
            if cells is None:
                break
            record = len(rows) + 2
            if len(rows) >= MAX_ROWS:
                raise ValueError(f"input exceeds {MAX_ROWS} data rows")
            if len(cells) != len(header):
                raise ValueError(f"record {record}: ragged row or blank record")
            row = {}
            provenance = {}
            for field in FIELDS:
                column = chosen[field]
                try:
                    row[field] = _typed(field, cells[column], syntax)
                except ValueError as error:
                    raise ValueError(f"record {record}, column {column + 1}, {field}: {error}") from error
                provenance[field] = {"record": record, "line_start": start_line,
                                     "line_end": reader.line_num, "column": column + 1, "header": header[column]}
            key = (row["document_id"], row["line_id"])
            if key in seen:
                raise ValueError(f"record {record}: duplicate document/line grain from record {seen[key]}")
            seen[key] = record
            rows.append({"values": row, "provenance": provenance})
        if not rows:
            raise ValueError("no data records")
    except csv.Error as error:
        raise ValueError(f"CSV parse failed near physical line {reader.line_num}") from error
    return {"version": 1, "source_id": source_id, "source_sha256": sha256(raw).hexdigest(),
            "review_ref": review, "mapping_sha256": sha256(json.dumps(mapping, sort_keys=True, separators=(",", ":"),
                                                                       ensure_ascii=True).encode("ascii")).hexdigest(),
            "grain": ["document_id", "line_id"], "rows": rows}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv")
    parser.add_argument("mapping")
    parser.add_argument("--source-id", required=True)
    args = parser.parse_args(argv)
    try:
        mapping = json.loads(_read(args.mapping).decode("utf-8"), object_pairs_hook=unique_pairs)
        result = map_sheet(_read(args.csv), mapping, args.source_id)
    except (ValueError, OSError, RecursionError) as error:
        print(f"sheet-map-contract: {error}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
