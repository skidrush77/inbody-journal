import argparse
import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import inbody_export as app


def options(**extra):
    return argparse.Namespace(**{"home_mode": "auto", "page_size": 100, "max_pages": 20, "delay": 0, **extra})


def rec(n, **extra):
    return {"DATETIMES": f"202609{n:02d}080000", "BCA": {"WT": 80 + n}, **extra}


class FakeClient:
    def __init__(self, pages, counts=None):
        self.pages = pages
        self.counts = counts or {}
        self.offsets = []

    def count(self, home):
        return self.counts.get(home)

    def page(self, home, index, size):
        self.offsets.append((home, index))
        value = self.pages.get((home, index), [])
        if isinstance(value, Exception):
            raise value
        return value


class ExportTests(unittest.TestCase):
    def test_short_pages_and_same_timestamp_different_values_survive(self):
        a, b, c = rec(1), rec(2), rec(2, MFA={"SMM": 35})
        fake = FakeClient({("true", 0): [a], ("true", 1): [b], ("false", 0): [a, c]}, {"true": 2, "false": 2})
        records, report = [], {"queries": []}
        app.collect(fake, report, records, options(), lambda x: None)
        self.assertEqual(records, [a, b, c])
        self.assertEqual(fake.offsets, [("true", 0), ("true", 1), ("true", 2), ("false", 0), ("false", 2)])
        self.assertTrue(all(x["status"] == "exhausted" for x in report["queries"]))

    def test_repeated_page_is_not_success(self):
        fake = FakeClient({("true", 0): [rec(1)], ("true", 1): [rec(1)]})
        records, report = [], {"queries": []}
        with self.assertRaises(app.ExportError) as err:
            app.collect(fake, report, records, options(), lambda x: None)
        self.assertEqual(err.exception.code, "REPEATED_PAGE")
        self.assertEqual(len(records), 1)

    def test_home_rejection_falls_back_but_reports_partial(self):
        fake = FakeClient({("true", 0): app.ExportError("API_REJECTED", "rejected"), ("false", 0): [rec(1)]})
        records, report = [], {"queries": []}
        with self.assertRaises(app.ExportError) as err:
            app.collect(fake, report, records, options(), lambda x: None)
        self.assertEqual(err.exception.code, "MODE_FAILED")
        self.assertEqual(len(records), 1)
        self.assertEqual(report["queries"][0]["status"], "failed")
        self.assertEqual(report["queries"][1]["status"], "exhausted")

    def test_auth_failure_does_not_retry_other_modes(self):
        fake = FakeClient({("true", 0): app.ExportError("HTTP_403", "denied")})
        with self.assertRaises(app.ExportError):
            app.collect(fake, {"queries": []}, [], options(), lambda x: None)
        self.assertEqual(fake.offsets, [("true", 0)])

    def test_count_mismatch_detects_missing_data(self):
        fake = FakeClient({("true", 0): [rec(1)]}, {"true": 2})
        with self.assertRaises(app.ExportError) as err:
            app.collect(fake, {"queries": []}, [], options(), lambda x: None)
        self.assertEqual(err.exception.code, "COUNT_MISMATCH")

    def test_page_limit_preserves_partial_records(self):
        records = []
        with self.assertRaises(app.ExportError) as err:
            app.collect(FakeClient({("true", 0): [rec(1)]}), {"queries": []}, records, options(max_pages=1), lambda x: None)
        self.assertEqual(err.exception.code, "PAGE_LIMIT")
        self.assertEqual(len(records), 1)

    def test_credentials_never_exported_but_unknown_metrics_preserved(self):
        row = rec(1, Token="secret-token", child={"LoginPW": "secret-password", "x": [1, 2]})
        clean = app.scrub_auth(row)
        self.assertEqual(clean["child"], {"x": [1, 2]})
        self.assertNotIn("secret", json.dumps(clean))
        self.assertNotIn("secret", json.dumps(app.shape(row)))

    def test_excel_and_exact_json(self):
        row = rec(1, field="=1+1", array=[1, 2], **{"BCA/WT": "literal"})
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            app.save(folder, [row], {"status": "partial"})
            self.assertEqual(json.loads((folder / "measurements.json").read_text())["records"], [row])
            with (folder / "all_fields.csv").open(encoding="utf-8-sig", newline="") as f:
                exported = list(csv.DictReader(f))[0]
            self.assertEqual(exported["/field"], "'=1+1")
            self.assertEqual(exported["/BCA~1WT"], "literal")
            self.assertEqual(exported["/BCA/WT"], "81")
            self.assertEqual(exported["/array"], "[1,2]")
            self.assertTrue((folder / "summary.csv").read_bytes().startswith(b"\xef\xbb\xbf"))
            self.assertNotIn("81", (folder / "diagnostic.json").read_text())

    def test_host_validation(self):
        self.assertEqual(app.trusted_base("https://appapi.lookinbody.com/V2/"), "https://appapi.lookinbody.com")
        for url in ["http://appapi.lookinbody.com", "https://lookinbody.com.evil.test", "https://evil.test",
                    "https://u:p@appapi.lookinbody.com", "https://appapi.lookinbody.com:8443",
                    "https://appapi.lookinbody.com?token=x", "https://appapi.lookinbody.com/not-an-api"]:
            with self.subTest(url=url), self.assertRaises(app.ExportError):
                app.trusted_base(url)

    def test_error_message_does_not_echo_server_secrets(self):
        with self.assertRaises(app.ExportError) as err:
            app.require_success({"IsSuccess": False, "ErrorMsg": "password=secret-token"}, login=True)
        self.assertNotIn("secret", str(err.exception))

    def test_real_client_request_contract_and_login_scope(self):
        class Transport:
            def __init__(self):
                self.calls = []

            def post(self, base, path, payload, token=None):
                self.calls.append((base, path, payload.copy(), token))
                if path == app.COUNTRY_PATH:
                    return {"IsSuccess": True, "Data": [
                        {"Type": "API", "Code2": "US", "Number": "1", "Domain": "https://us.lookinbody.com"},
                        {"Type": "API", "Code2": "KR", "Number": "82", "Domain": "https://kr.lookinbody.com/V2"}]}
                if path == app.LOGIN_PATH:
                    return {"IsSuccess": True, "Token": "private-jwt", "RefreshToken": "private-refresh", "Data": {"UID": "own-uid"}}
                return {"IsSuccess": True, "Data": [rec(1)]}

        transport = Transport()
        client = app.InBodyClient("KR", transport)
        client.login("01000000000", "private-pw")
        client.page("true", 0, 100)
        base, path, payload, token = transport.calls[-1]
        self.assertEqual(base, "https://kr.lookinbody.com")
        self.assertEqual(payload["uid"], "own-uid")
        self.assertEqual(payload["CountryCode"], "82")
        self.assertEqual(payload["UseInBodyHomeDevice"], "true")
        self.assertEqual(token, "private-jwt")
        self.assertNotIn("LoginPW", payload)
        self.assertNotIn("private", json.dumps(client.response_shapes))
        client.close()
        self.assertIsNone(client.token)

    def test_demo_has_no_network(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(app.Transport, "post", side_effect=AssertionError("network called")):
            self.assertEqual(app.main(["--demo", "--output", directory]), 0)
            folders = list(Path(directory).iterdir())
            self.assertEqual(len(folders), 1)
            self.assertEqual(json.loads((folders[0] / "measurements.json").read_text())["status"], "demo_only")

    def test_cli_partial_failure_saves_records_without_credentials(self):
        class PartialClient(FakeClient):
            def __init__(self, country):
                super().__init__({("true", 0): [rec(1)], ("true", 1): app.ExportError("HTTP_429", "rate limited")})
                self.base = "https://kr.lookinbody.com"
                self.response_shapes = {"login": {"Token": "str"}}

            def resolve(self):
                return self.base

            def login(self, login_id, password):
                pass

            def close(self):
                pass

        with tempfile.TemporaryDirectory() as directory, patch.object(app, "InBodyClient", PartialClient), patch.object(app, "read_credentials", return_value=("01000000000", "not-for-files")):
            self.assertEqual(app.main(["--output", directory, "--delay", "0"]), 2)
            folder = next(Path(directory).iterdir())
            report = json.loads((folder / "diagnostic.json").read_text())
            self.assertEqual(report["status"], "partial")
            self.assertEqual(report["error_code"], "HTTP_429")
            self.assertEqual(report["exported_unique_records"], 1)
            for path in folder.iterdir():
                text = path.read_text(encoding="utf-8-sig")
                self.assertNotIn("not-for-files", text)
                self.assertNotIn("01000000000", text)


if __name__ == "__main__":
    unittest.main()
