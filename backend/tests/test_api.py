from __future__ import annotations

import asyncio
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app import main
from backend.app import connectors


class ApiFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="spectra-test-")
        self.env = patch.dict(os.environ, {"SPECTRA_DATA_DIR": self.temp.name})
        self.env.start()
        self.client = TestClient(main.app, base_url="http://127.0.0.1")
        self.client.__enter__()

    def tearDown(self) -> None:
        self.client.__exit__(None, None, None)
        self.env.stop()
        self.temp.cleanup()

    def test_health_and_connector_configuration(self) -> None:
        self.assertEqual(self.client.get("/api/v1/health").status_code, 200)
        with patch.dict(os.environ, {"SPECTRA_SHERLOCK_PATH": str(Path(self.temp.name) / "sherlock.exe")}):
            Path(os.environ["SPECTRA_SHERLOCK_PATH"]).write_bytes(b"mock")
            rows = {row["id"]: row for row in self.client.get("/api/v1/connectors").json()}
            self.assertTrue(rows["sherlock"]["ready"])
            self.assertEqual(os.path.normcase(rows["sherlock"]["path"]), os.path.normcase(os.environ["SPECTRA_SHERLOCK_PATH"]))

    def test_full_catalogue_is_registered_with_truthful_status(self) -> None:
        rows = self.client.get("/api/v1/connectors").json()
        self.assertEqual(len(rows), 182)
        self.assertEqual(len({row["id"] for row in rows}), 182)
        self.assertEqual(sum(row["status"] == "planned" for row in rows), 176)
        self.assertTrue(all(row["ready"] for row in rows if row["status"] == "ready"))
        self.assertTrue(all(row["status_reason"] for row in rows if row["status"] == "planned"))

    def test_scope_is_required_and_indicator_is_validated(self) -> None:
        payload = {"target": "example.org", "purpose": "Authorized public research", "scope_confirmed": False}
        self.assertEqual(self.client.post("/api/v1/investigations", json=payload).status_code, 400)
        payload["scope_confirmed"] = True
        payload["target"] = "not a valid target !!!"
        self.assertEqual(self.client.post("/api/v1/investigations", json=payload).status_code, 422)

    def test_collection_runs_and_persists_findings(self) -> None:
        payload = {"target": "example.org", "purpose": "Authorized public research", "scope_confirmed": True}
        case = self.client.post("/api/v1/investigations", json=payload)
        self.assertEqual(case.status_code, 201)
        case_id = case.json()["id"]

        async def fake_connector(connector_id: str, target_type: str, target: str):
            return [{"entity_type": "domain", "canonical_value": target, "relation": "test_observation",
                     "summary": "Mocked test observation", "source": "RDAP", "collected_at": "2026-01-01T00:00:00+00:00",
                     "raw": {"fixture": "test"}}]

        with patch.object(main.connectors, "run_connector", fake_connector):
            response = self.client.post(f"/api/v1/investigations/{case_id}/collect", json={"connector_ids": ["rdap"]})
            self.assertEqual(response.status_code, 202, response.text)
            job = self.client.get(f"/api/v1/jobs/{response.json()['id']}")
            self.assertEqual(job.status_code, 200)
            self.assertEqual(job.json()["status"], "completed")
            self.assertEqual(len(job.json()["findings"]), 1)
            finding = job.json()["findings"][0]
            verified = self.client.get(f"/api/v1/evidence/{finding['id']}/verify")
            self.assertTrue(verified.json()["valid"])
            for kind, content_type in (("json", "application/json"), ("csv", "text/csv"),
                                       ("pdf", "application/pdf"), ("stix", "application/json")):
                report = self.client.get(f"/api/v1/investigations/{case_id}/reports/{kind}")
                self.assertEqual(report.status_code, 200, report.text)
                self.assertIn(content_type, report.headers["content-type"])

    def test_rejects_unsupported_and_unknown_connectors(self) -> None:
        case = self.client.post("/api/v1/investigations", json={"target": "example.org", "purpose": "Authorized research", "scope_confirmed": True}).json()
        self.assertEqual(self.client.post(f"/api/v1/investigations/{case['id']}/collect", json={"connector_ids": ["sherlock"]}).status_code, 422)
        self.assertEqual(self.client.post(f"/api/v1/investigations/{case['id']}/collect", json={"connector_ids": ["missing"]}).status_code, 422)

    def test_certificate_names_require_a_domain_label_boundary(self) -> None:
        async def fake_json(*args, **kwargs):
            return [
                {"name_value": "sub.example.com", "not_before": "2025-01-01"},
                {"name_value": "example.com.evil.test"},
                {"name_value": "notexample.com"},
            ]

        async def collect():
            with patch.object(connectors, "_get_json", fake_json):
                return await connectors._crtsh(None, "example.com")

        findings = asyncio.run(collect())
        self.assertEqual([item["canonical_value"] for item in findings], ["sub.example.com"])


if __name__ == "__main__":
    unittest.main()
