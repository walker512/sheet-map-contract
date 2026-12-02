from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from sheet_map import map_sheet, MAX_ROWS

HERE = Path(__file__).resolve().parent
MAP = json.loads((HERE / "mapping.json").read_text())
SOURCE = (HERE / "demo.csv").read_bytes()


class SheetMapTest(unittest.TestCase):
    def check(self, raw=SOURCE, mapping=MAP):
        return map_sheet(raw, mapping, "fixture")

    def test_expected_values_and_currency_distinction(self):
        rows = [row["values"] for row in self.check()["rows"]]
        self.assertEqual(rows[0], {"document_id":"0007","line_id":"01","date":"2026-05-04",
                                   "currency":"CNY","amount_minor":1900})
        self.assertEqual(rows[1]["amount_minor"], -500)
        self.assertEqual(rows[0]["amount_minor"], rows[2]["amount_minor"])
        self.assertNotEqual(rows[0]["currency"], rows[2]["currency"])

    def test_multiline_provenance(self):
        result = self.check()
        p = result["rows"][1]["provenance"]["amount_minor"]
        self.assertEqual(p, {"record":3,"line_start":3,"line_end":4,"column":5,"header":"Value (minor)"})
        self.assertEqual(result["rows"][2]["provenance"]["date"]["line_start"], 5)
        self.assertNotIn("Comment", json.dumps(result))

    def test_source_and_map_hash(self):
        original = self.check()
        self.assertEqual(original["source_sha256"], sha256(SOURCE).hexdigest())
        self.assertEqual(original, self.check(mapping=dict(reversed(tuple(MAP.items())))))
        new = dict(MAP, review_ref="different")
        self.assertNotEqual(original["mapping_sha256"], self.check(mapping=new)["mapping_sha256"])

    def test_header_alias_alternative(self):
        r = self.check(SOURCE.replace(b"Invoice", b"DocRef"))
        self.assertEqual(r["rows"][0]["provenance"]["document_id"]["header"], "DocRef")

    def test_alternative_aliases_both_present(self):
        with self.assertRaisesRegex(ValueError, "found 2"):
            self.check(SOURCE.replace(b"Comment", b"DocRef"))

    def test_same_source_cannot_be_mapped_to_multiple_fields(self):
        mapping = deepcopy(MAP)
        mapping["fields"]["line_id"].append("Invoice")
        with self.assertRaisesRegex(ValueError, "more than one"):
            self.check(mapping=mapping)

    def test_missing_duplicate_and_ragged(self):
        fixtures = [(SOURCE.replace(b"Posted", b"Other"), "found 0"),
                    (SOURCE.replace(b"Comment", b"Entry"), "duplicate CSV header"),
                    (SOURCE.replace(b"CNY,1900,", b"CNY,"), "ragged")]
        for raw, expected in fixtures:
            with self.subTest(expected=expected), self.assertRaisesRegex(ValueError, expected):
                self.check(raw)

    def test_calendar_and_explicit_order(self):
        raw = SOURCE.split(b"\n", 2)[0] + b"\n" + SOURCE.split(b"\n", 2)[1] + b"\n"
        self.assertEqual(self.check(raw, dict(MAP, date_format="mdy_slash"))["rows"][0]["values"]["date"],"2026-04-05")
        for token in [b"2026-05-04", b"4/05/2026", b"31/04/2026", b"29/02/2026", b" 04/05/2026"]:
            with self.subTest(token=token), self.assertRaisesRegex(ValueError, "date"):
                self.check(raw.replace(b"04/05/2026", token))

    def test_minor_amounts(self):
        for token in [b"1.90",b"01",b"-0",b"1e3",b"+1",b"1000000000000000",b" 100",b""]:
            with self.subTest(token=token), self.assertRaisesRegex(ValueError, "amount_minor"):
                self.check(SOURCE.replace(b"1900", token))
        self.assertEqual(self.check(SOURCE.replace(b"1900", b"999999999999999"))["rows"][0]["values"]["amount_minor"],999999999999999)

    def test_currency_form_only(self):
        for value in [b"cny",b"CN",b"123",b"USD "]:
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "currency"):
                self.check(SOURCE.replace(b"CNY",value))

    def test_duplicate_grain_and_distinct_lines(self):
        self.assertEqual(len(self.check()["rows"]), 3)
        with self.assertRaisesRegex(ValueError, "from record 2"):
            self.check(SOURCE.replace(b"0007,02",b"0007,01"))

    def test_utf8_bom_keeps_record_number_and_hash(self):
        original, bom = self.check(), self.check(b"\xef\xbb\xbf" + SOURCE)
        self.assertEqual(original["rows"],bom["rows"])
        self.assertNotEqual(original["source_sha256"],bom["source_sha256"])

    def test_require_review_and_data(self):
        for review in ["","first last", "../local"]:
            with self.subTest(review=review), self.assertRaisesRegex(ValueError, "review_ref"):
                self.check(mapping=dict(MAP, review_ref=review))
        with self.assertRaisesRegex(ValueError, "no data"):
            self.check(SOURCE.split(b"\n")[0]+b"\n")

    def test_row_limit_rejects_without_partial_results(self):
        fields = b"Invoice,Entry,Posted,CCY,Value (minor)\n"
        raw = fields + "".join(f"row-{i},01,04/05/2026,CNY,1\n" for i in range(MAX_ROWS+1)).encode()
        with self.assertRaisesRegex(ValueError, "exceeds"):
            self.check(raw)

    def test_cli_normal_failure_no_partial_and_reproducibility(self):
        argv = [sys.executable,str(HERE/"sheet_map.py"),str(HERE/"demo.csv"),
                str(HERE/"mapping.json"),"--source-id","fixture"]
        a, b = [subprocess.run(argv,capture_output=True,check=True) for _ in range(2)]
        self.assertEqual(a.stdout,b.stdout)
        self.assertEqual(json.loads(a.stdout), self.check())
        with tempfile.TemporaryDirectory() as temp:
            bad = Path(temp)/"bad.json"
            bad.write_text('{"version":1,"version":2}')
            argv[3] = str(bad)
            failed = subprocess.run(argv,capture_output=True)
        self.assertEqual(failed.returncode,2)
        self.assertEqual(failed.stdout,b"")
        self.assertIn(b"duplicate JSON key",failed.stderr)

    def test_naive_inference_loses_identifier_and_date_semantics(self):
        first = self.check()["rows"][0]["values"]
        self.assertEqual(str(int(first["document_id"])), "7")
        self.assertNotEqual(str(int(first["document_id"])), first["document_id"])
        self.assertEqual(self.check()["rows"][0]["values"]["date"], "2026-05-04")


if __name__ == "__main__":
    unittest.main()
