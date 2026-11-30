"""End-to-end API tests through FastAPI's TestClient (real analysers)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_static_analysis_service
from app.core.config import Settings, get_settings
from app.main import create_app

pytestmark = pytest.mark.integration

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"
API = "/api/v1"


@pytest.fixture
def client() -> Iterator[TestClient]:
    settings = Settings(_env_file=None, environment="test", max_source_bytes=50_000)
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    with TestClient(app) as test_client:
        yield test_client


def test_health_reports_tools(client: TestClient) -> None:
    response = client.get(f"{API}/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["environment"] == "test"
    assert set(body["tools"]) == {"ruff", "pylint"}


def test_static_analysis_of_buggy_example(client: TestClient) -> None:
    source = (EXAMPLES / "buggy_inventory.py").read_text()
    response = client.post(
        f"{API}/analysis/static",
        json={"filename": "buggy_inventory.py", "source_code": source},
    )
    assert response.status_code == 200
    report = response.json()
    rules = {f["rule_id"] for f in report["findings"]}
    expected = {"TP101", "TP201", "TP202", "TP205", "TP206", "TP207", "TP210", "TP212", "TP401"}
    assert expected <= rules
    assert report["syntax_valid"] is True
    assert report["summary"]["grade"] == "F"
    assert report["metrics"]["function_count"] == 7  # add_item … classify
    assert all(t["status"] in {"ok", "unavailable"} for t in report["tools"])


def test_clean_example_scores_well(client: TestClient) -> None:
    source = (EXAMPLES / "clean_module.py").read_text()
    response = client.post(
        f"{API}/analysis/static", json={"filename": "clean_module.py", "source_code": source}
    )
    assert response.status_code == 200
    assert response.json()["summary"]["grade"] == "A"


def test_syntax_error_returns_report_not_error(client: TestClient) -> None:
    response = client.post(f"{API}/analysis/static", json={"source_code": "def f(:\n"})
    assert response.status_code == 200
    body = response.json()
    assert body["syntax_valid"] is False
    assert body["findings"][0]["severity"] == "critical"


@pytest.mark.parametrize(
    "filename",
    ["../etc/passwd.py", "/abs/path.py", "dir/file.py", "noext", "evil.sh", ".hidden.py"],
)
def test_unsafe_filenames_rejected(client: TestClient, filename: str) -> None:
    response = client.post(
        f"{API}/analysis/static", json={"filename": filename, "source_code": "x = 1\n"}
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


@pytest.mark.parametrize(
    "payload",
    [
        {"source_code": ""},
        {"source_code": "   \n"},
        {"source_code": "x = 1\x00"},
        {"source_code": "x = 1", "unexpected": True},
        {"source_code": "x = 1", "options": {"enable_magic": True}},
    ],
)
def test_invalid_payloads_rejected(client: TestClient, payload: dict[str, object]) -> None:
    response = client.post(f"{API}/analysis/static", json=payload)
    assert response.status_code == 422


def test_oversized_source_rejected(client: TestClient) -> None:
    response = client.post(f"{API}/analysis/static", json={"source_code": "x = 1\n" * 20_000})
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "source_too_large"


def test_upload_endpoint(client: TestClient) -> None:
    response = client.post(
        f"{API}/analysis/static/upload",
        files={"file": ("mod.py", b"import os\n", "text/x-python")},
        params={"enable_pylint": "false"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["filename"] == "mod.py"
    assert body["findings"][0]["rule_id"] == "TP101"
    assert {t["name"]: t["status"] for t in body["tools"]}["pylint"] == "skipped"


def test_upload_rejects_non_utf8(client: TestClient) -> None:
    response = client.post(
        f"{API}/analysis/static/upload",
        files={"file": ("mod.py", b"\xff\xfe\x00bad", "text/plain")},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_source"


def test_upload_rejects_bad_filename(client: TestClient) -> None:
    response = client.post(
        f"{API}/analysis/static/upload", files={"file": ("payload.exe", b"x = 1\n", "text/plain")}
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_source"


def test_upload_rejects_oversized_file(client: TestClient) -> None:
    response = client.post(
        f"{API}/analysis/static/upload",
        files={"file": ("big.py", b"x = 1\n" * 20_000, "text/plain")},
    )
    assert response.status_code == 413


def test_unexpected_errors_do_not_leak_details() -> None:
    class Exploding:
        def analyze(self, _request):
            raise RuntimeError("secret internal path /srv/app")

        def tool_availability(self):
            return {}

    settings = Settings(_env_file=None, environment="test")
    app = create_app(settings)
    app.dependency_overrides[get_static_analysis_service] = Exploding
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post(f"{API}/analysis/static", json={"source_code": "x = 1\n"})
    assert response.status_code == 500
    assert "secret" not in response.text
    assert response.json()["error"]["code"] == "internal_error"


def test_openapi_schema_available(client: TestClient) -> None:
    paths = client.get("/openapi.json").json()["paths"]
    assert f"{API}/analysis/static" in paths
    assert f"{API}/analysis/static/upload" in paths
