from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from . import analysis, llm
from .importer import ImportError_, parse_csv
from .models import AnalysisRun, Review

CSV = (
    "review_id,date,city,platform,rating,review_text\n"
    "T-1,2026-07-01,Pune,android,1,Delivery was very late and the rider was rude\n"
    "T-2,2026-08-02,Delhi,ios,5,ok\n"
)


def upload(text=CSV):
    return {"file": SimpleUploadedFile("r.csv", text.encode(), content_type="text/csv")}


class ImportTests(TestCase):
    def test_parse_valid(self):
        rows = parse_csv(CSV.encode())
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["rating"], 1)

    def test_missing_column_rejected(self):
        with self.assertRaises(ImportError_):
            parse_csv(b"review_id,date\nT-1,2026-07-01\n")

    def test_bad_date_rejected(self):
        with self.assertRaises(ImportError_):
            parse_csv(CSV.replace("2026-07-01", "01/07/2026").encode())

    @mock.patch.object(analysis, "start")
    def test_endpoint_imports_and_is_idempotent_per_id(self, _start):
        r = self.client.post("/api/import", upload())
        self.assertEqual(r.status_code, 202)
        self.client.post("/api/import", upload())  # same ids again -> no duplicates
        self.assertEqual(Review.objects.count(), 2)

    def test_endpoint_without_file_is_400(self):
        self.assertEqual(self.client.post("/api/import").status_code, 400)


class ExportTests(TestCase):
    TAXONOMY = {"themes": [{"name": "Delivery", "sub_themes": ["Delivery Time", "Rider Behaviour"]}]}
    TAGS = {"results": [
        {"id": "T-1", "labels": [{"theme": "Delivery", "sub_theme": "Delivery Time", "sentiment": "negative"},
                                 {"theme": "Delivery", "sub_theme": "Rider Behaviour", "sentiment": "negative"}]},
        {"id": "T-2", "labels": []},
    ]}

    def fake_llm(self, system, user, **kw):
        return self.TAXONOMY if system is analysis.DISCOVER_SYSTEM else self.TAGS

    def test_export_202_while_running_then_csv(self):
        with mock.patch.object(analysis, "start"):
            self.client.post("/api/import", upload())
        self.assertEqual(self.client.get("/api/export/labels.csv").status_code, 202)

        run = AnalysisRun.objects.latest("id")
        with mock.patch.object(llm, "ask_json", self.fake_llm), mock.patch.object(llm, "is_configured", return_value=True):
            analysis._run(run.id)

        r = self.client.get("/api/export/labels.csv")
        self.assertEqual(r.status_code, 200)
        lines = r.content.decode().strip().splitlines()
        self.assertEqual(lines[0], "review_id,theme,sub_theme,sentiment")
        self.assertIn("T-1,Delivery,Delivery Time,negative", lines)
        self.assertIn("T-1,Delivery,Rider Behaviour,negative", lines)  # multi-theme review -> 2 rows
        self.assertIn("T-2,NONE,NONE,neutral", lines)  # content-free review -> NONE

    def test_no_key_is_reported_not_crashed(self):
        with mock.patch.object(analysis, "start"):
            self.client.post("/api/import", upload())
        with mock.patch.object(llm, "is_configured", return_value=False):
            analysis._run(AnalysisRun.objects.latest("id").id)
        self.assertEqual(self.client.get("/api/status").json()["run"]["status"], "no_key")
        self.assertEqual(self.client.get("/api/export/labels.csv").status_code, 503)

    def test_themes_endpoint_counts_and_filters(self):
        with mock.patch.object(analysis, "start"):
            self.client.post("/api/import", upload())
        with mock.patch.object(llm, "ask_json", self.fake_llm), mock.patch.object(llm, "is_configured", return_value=True):
            analysis._run(AnalysisRun.objects.latest("id").id)
        d = self.client.get("/api/themes").json()
        self.assertEqual(d["themes"][0]["name"], "Delivery")
        self.assertEqual(d["themes"][0]["count"], 1)  # one review, two labels -> counted once
        self.assertEqual(d["themes"][0]["negative"], 2)
        self.assertEqual(self.client.get("/api/themes?city=Delhi").json()["themes"], [])


class LLMJsonTests(TestCase):
    def test_extracts_json_from_fenced_text(self):
        self.assertEqual(llm.extract_json('```json\n{"a": 1}\n```'), {"a": 1})
