import importlib.util
import json
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).parents[2]


@pytest.fixture
def reporter():
    spec = importlib.util.spec_from_file_location(
        "monitor_reporter", ROOT / "scripts/report_monitor_failure.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_existing_discussion_is_updated_without_new_issue_or_comment(reporter):
    calls = []

    def handler(request):
        calls.append(request)
        if request.method == "GET":
            return httpx.Response(
                200,
                json=[
                    {"number": 164, "title": reporter.TITLE, "body": "Other alert"},
                    {
                        "number": 163,
                        "title": reporter.TITLE,
                        "body": "Original discussion",
                    },
                ],
            )
        assert request.method == "PATCH"
        assert request.url.path.endswith("/issues/163")
        payload = json.loads(request.content)
        assert payload["body"].startswith("Original discussion\n\n")
        assert "New diagnostics" in payload["body"]
        assert "https://example.test/run" in payload["body"]
        return httpx.Response(200, json={"number": 163})

    with httpx.Client(
        base_url="https://api.github.com", transport=httpx.MockTransport(handler)
    ) as client:
        assert reporter.report_failure(
            client, "lehcimhdz/legismex", "New diagnostics", "https://example.test/run"
        ) == ("updated", 163)
    assert len(calls) == 2


def test_identical_diagnostics_do_not_generate_any_mutation(reporter):
    def handler(request):
        assert request.method == "GET"
        return httpx.Response(
            200,
            json=[
                {
                    "number": 163,
                    "title": reporter.TITLE,
                    "body": f"Original\n\n{reporter.MARKER}\nSame diagnostics\n\n[Previous run](https://example.test/old)",
                }
            ],
        )

    with httpx.Client(
        base_url="https://api.github.com", transport=httpx.MockTransport(handler)
    ) as client:
        assert reporter.report_failure(
            client, "lehcimhdz/legismex", "Same diagnostics", "https://example.test/new"
        ) == ("unchanged", 163)


def test_changed_diagnostics_replace_only_generated_section(reporter):
    def handler(request):
        if request.method == "GET":
            return httpx.Response(
                200,
                json=[
                    {
                        "number": 163,
                        "title": reporter.TITLE,
                        "body": f"Original issue context\n\n{reporter.MARKER}\nOld diagnostics\n\nOld link",
                    }
                ],
            )
        assert request.method == "PATCH"
        body = json.loads(request.content)["body"]
        assert body.startswith("Original issue context\n\n")
        assert body.count(reporter.MARKER) == 1
        assert "Old diagnostics" not in body
        assert "Old link" not in body
        assert "Changed diagnostics" in body
        return httpx.Response(200, json={"number": 163})

    with httpx.Client(
        base_url="https://api.github.com", transport=httpx.MockTransport(handler)
    ) as client:
        assert reporter.report_failure(
            client,
            "lehcimhdz/legismex",
            "Changed diagnostics",
            "https://example.test/new",
        ) == ("updated", 163)


def test_creates_issue_only_when_no_matching_open_issue_exists(reporter):
    def handler(request):
        if request.method == "GET":
            return httpx.Response(
                200, json=[{"number": 999, "title": reporter.TITLE, "pull_request": {}}]
            )
        assert request.method == "POST"
        payload = json.loads(request.content)
        assert payload["title"] == reporter.TITLE
        assert payload["labels"] == ["bug"]
        return httpx.Response(201, json={"number": 200})

    with httpx.Client(
        base_url="https://api.github.com", transport=httpx.MockTransport(handler)
    ) as client:
        assert reporter.report_failure(
            client, "lehcimhdz/legismex", "Diagnostics", "https://example.test/run"
        ) == ("created", 200)


def test_existing_alert_on_later_page_is_reused(reporter):
    calls = []

    def handler(request):
        calls.append(request)
        if request.method == "GET":
            if request.url.params["page"] == "1":
                return httpx.Response(
                    200, json=[{"number": n, "title": "Unrelated"} for n in range(100)]
                )
            return httpx.Response(
                200, json=[{"number": 164, "title": reporter.TITLE, "body": "Original"}]
            )
        assert request.method == "PATCH" and request.url.path.endswith("/164")
        return httpx.Response(200, json={"number": 164})

    with httpx.Client(
        base_url="https://api.github.com", transport=httpx.MockTransport(handler)
    ) as client:
        assert reporter.report_failure(
            client, "lehcimhdz/legismex", "Diagnostics", "https://example.test/run"
        ) == ("updated", 164)
    assert len(calls) == 3


def test_reporting_permission_error_is_propagated(reporter):
    with httpx.Client(
        base_url="https://api.github.com",
        transport=httpx.MockTransport(lambda _: httpx.Response(403)),
    ) as client:
        with pytest.raises(httpx.HTTPStatusError):
            reporter.report_failure(
                client, "lehcimhdz/legismex", "Diagnostics", "https://example.test/run"
            )
