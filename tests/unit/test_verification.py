import importlib.util
import runpy
import sys
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest

from legismex import AguascalientesClient

ROOT = Path(__file__).parents[2]


@pytest.fixture
def runner():
    spec = importlib.util.spec_from_file_location("legismex_verify", ROOT / "verify.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_verification_script_propagates_scraper_error():
    request = httpx.Request("GET", "https://example.gob.mx")
    error = httpx.ConnectError("offline", request=request)
    with patch.object(AguascalientesClient, "obtener_promociones", side_effect=error):
        with pytest.raises(httpx.ConnectError):
            runpy.run_path(
                str(ROOT / "tests/verify_aguascalientes_congreso.py"),
                run_name="__main__",
            )


def test_verification_runner_rejects_unmatched_state(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["verify.py", "--estado", "estado_inexistente"])
    with pytest.raises(SystemExit) as exc_info:
        runpy.run_path(str(ROOT / "verify.py"), run_name="__main__")
    assert exc_info.value.code == 1


def test_verification_runner_preserves_stdout_diagnostics(tmp_path, capsys, runner):
    script = tmp_path / "fails.py"
    script.write_text(
        'print("Provider is unavailable")\nprint("x" * 1000)\nraise SystemExit(1)\n'
    )
    success, output = runner.run_script(str(script))
    assert not success
    assert "Provider is unavailable" in output
    assert "Provider is unavailable" in capsys.readouterr().out


def test_verification_retries_timeout_and_keeps_both_attempts(
    tmp_path, runner, monkeypatch
):
    monkeypatch.setattr(runner.time, "sleep", lambda _: None)
    script = tmp_path / "recovers.py"
    marker = tmp_path / "attempted"
    script.write_text(
        "from pathlib import Path\n"
        f"marker = Path({str(marker)!r})\n"
        "if not marker.exists():\n"
        "    marker.touch()\n"
        "    print('httpx.ConnectTimeout: timed out')\n"
        "    raise SystemExit(1)\n"
        "print('recovered')\n"
    )
    attempts = []
    success, output = runner.run_script(str(script), retries=1, attempts=attempts)
    assert success
    assert "ConnectTimeout" in output and "recovered" in output
    assert len(attempts) == 2
    assert attempts[0]["cause"] == "timeout"


@pytest.mark.parametrize(
    "diagnostic,kind",
    [
        ("httpx.ConnectError: [Errno -2] Name or service not known", "dns"),
        ("CERTIFICATE_VERIFY_FAILED", "tls"),
        ("httpx.HTTPStatusError: Client error '403 Forbidden'", "http_403"),
        (
            "legismex.exceptions.APIResponseError: HTTP 403 en https://example.gob.mx",
            "http_403",
        ),
        ("ValueError: invalid HTML", "script"),
    ],
)
def test_permanent_failures_are_not_retried(diagnostic, kind, runner, monkeypatch):
    calls = []

    def fail(path):
        calls.append(path)
        return False, diagnostic

    monkeypatch.setattr(runner, "_run_script_once", fail)
    attempts = []
    success, _ = runner.run_script("provider.py", retries=3, attempts=attempts)
    assert not success
    assert len(calls) == 1
    assert attempts[-1]["cause"] == kind


def test_exhausted_transient_failure_stays_failed(runner, monkeypatch):
    monkeypatch.setattr(runner.time, "sleep", lambda _: None)
    monkeypatch.setattr(
        runner,
        "_run_script_once",
        lambda _: (False, "Server error '503 Service Unavailable'"),
    )
    attempts = []
    success, _ = runner.run_script("provider.py", retries=1, attempts=attempts)
    assert not success
    assert len(attempts) == 2


@pytest.mark.parametrize("status_code", [403, 503])
def test_real_multiline_http_traceback_preserves_retry_policy(
    status_code, runner, monkeypatch
):
    import traceback

    try:
        httpx.Response(
            status_code, request=httpx.Request("GET", "https://example.gob.mx")
        ).raise_for_status()
    except httpx.HTTPStatusError:
        diagnostics = traceback.format_exc()
    assert runner._failure_kind(diagnostics) == f"http_{status_code}"
    responses = iter([(False, diagnostics), (True, "Recovered")])
    monkeypatch.setattr(runner, "_run_script_once", lambda _: next(responses))
    monkeypatch.setattr(runner.time, "sleep", lambda _: None)
    attempts = []
    success, _ = runner.run_script("provider.py", retries=1, attempts=attempts)
    assert success == (status_code == 503)
    assert len(attempts) == (2 if status_code == 503 else 1)


def test_timeout_retains_partial_stdout_and_stderr(runner, monkeypatch):
    import subprocess

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(
            "provider.py",
            60,
            output=b"Connecting to provider",
            stderr=b"request started",
        )

    monkeypatch.setattr(runner.subprocess, "run", timeout)
    success, output = runner.run_script("provider.py")
    assert not success
    assert "Connecting to provider" in output
    assert "request started" in output
    assert runner._failure_kind(output) == "timeout"


def test_cli_writes_full_report_and_returns_failure(tmp_path, runner, monkeypatch):
    import json

    script = tmp_path / "verify_provider_po.py"
    script.write_text(
        "print('httpx.ConnectError: Name or service not known')\nraise SystemExit(1)\n"
    )
    monkeypatch.setattr(runner.glob, "glob", lambda _: [str(script)])
    report_dir = tmp_path / "report"
    monkeypatch.setattr(
        sys, "argv", ["verify.py", "--all", "--report-dir", str(report_dir)]
    )
    with pytest.raises(SystemExit) as exc_info:
        runner.main()
    assert exc_info.value.code == 1
    results = json.loads((report_dir / "summary.json").read_text())
    assert results == [
        {"script": script.name, "status": "fail", "cause": "dns", "attempts": 1}
    ]
    assert "dns" in (report_dir / "summary.md").read_text()
    assert (
        "Name or service not known" in (report_dir / (script.name + ".log")).read_text()
    )


def _run_cli_scripts(tmp_path, runner, monkeypatch, scripts):
    import json

    paths = []
    for name, code in scripts.items():
        path = tmp_path / name
        path.write_text(code, encoding="utf-8")
        paths.append(str(path))
    monkeypatch.setattr(runner.glob, "glob", lambda _: paths)
    directory = tmp_path / "report"
    monkeypatch.setattr(
        sys, "argv", ["verify.py", "--all", "--report-dir", str(directory)]
    )
    with pytest.raises(SystemExit) as exc_info:
        runner.main()
    return exc_info.value.code, json.loads((directory / "summary.json").read_text())


OAXACA_DNS_SCRIPT = (
    "import httpx\n"
    "print('LEGISMEX_FAILED_HOST=periodicooficial.oaxaca.gob.mx')\n"
    "raise httpx.ConnectError('[Errno -2] Name or service not known')\n"
)


def test_known_oaxaca_dns_is_visible_warning_with_successful_exit(
    tmp_path, runner, monkeypatch, capsys
):
    code, results = _run_cli_scripts(
        tmp_path, runner, monkeypatch, {"verify_oaxaca_po.py": OAXACA_DNS_SCRIPT}
    )
    assert code == 0
    assert results == [
        {
            "script": "verify_oaxaca_po.py",
            "status": "unavailable",
            "cause": "dns",
            "attempts": 1,
            "tracking_issue": runner.OAXACA_DNS_ISSUE,
        }
    ]
    output = capsys.readouterr().out
    assert "::warning" in output
    assert "¡Todo parece funcionar correctamente!" not in output
    assert "Fuentes no disponibles: 1" in output
    assert "ConnectError" in (tmp_path / "report/verify_oaxaca_po.py.log").read_text()
    assert "[#163]" in (tmp_path / "report/summary.md").read_text()


@pytest.mark.parametrize(
    "script_name,script",
    [
        ("verify_another_po.py", OAXACA_DNS_SCRIPT),
        (
            "verify_oaxaca_po.py",
            OAXACA_DNS_SCRIPT.replace(
                "periodicooficial.oaxaca.gob.mx", "unexpected.example"
            ),
        ),
        (
            "verify_oaxaca_po.py",
            OAXACA_DNS_SCRIPT.replace(
                "print('LEGISMEX_FAILED_HOST=periodicooficial.oaxaca.gob.mx')\n", ""
            ),
        ),
        (
            "verify_oaxaca_po.py",
            "print('LEGISMEX_FAILED_HOST=periodicooficial.oaxaca.gob.mx')\n"
            "print('Name or service not known')\nraise ValueError('Parser broken')\n",
        ),
        ("verify_oaxaca_po.py", "raise ValueError('Parser broken')\n"),
        (
            "verify_oaxaca_po.py",
            "import httpx\nraise httpx.ConnectError('CERTIFICATE_VERIFY_FAILED')\n",
        ),
        (
            "verify_oaxaca_po.py",
            "import httpx\nraise httpx.ConnectTimeout('timed out')\n",
        ),
        (
            "verify_oaxaca_po.py",
            "import httpx\nhttpx.Response(403, request=httpx.Request('GET','https://example.gob.mx')).raise_for_status()\n",
        ),
    ],
)
def test_unexpected_failure_still_blocks_audit(
    tmp_path, runner, monkeypatch, script_name, script
):
    code, results = _run_cli_scripts(
        tmp_path, runner, monkeypatch, {script_name: script}
    )
    assert code == 1
    assert results[0]["status"] == "fail"
    assert "tracking_issue" not in results[0]


def test_oaxaca_recovery_returns_ok_not_unavailable(tmp_path, runner, monkeypatch):
    code, results = _run_cli_scripts(
        tmp_path, runner, monkeypatch, {"verify_oaxaca_po.py": "print('Recovered')\n"}
    )
    assert code == 0
    assert results[0]["status"] == "ok"
    assert "tracking_issue" not in results[0]


def test_other_failure_is_not_hidden_by_oaxaca_warning(tmp_path, runner, monkeypatch):
    code, results = _run_cli_scripts(
        tmp_path,
        runner,
        monkeypatch,
        {
            "verify_oaxaca_po.py": OAXACA_DNS_SCRIPT,
            "verify_other_po.py": "raise ValueError('broken parser')\n",
        },
    )
    assert code == 1
    assert [row["status"] for row in results] == ["unavailable", "fail"]


def test_oaxaca_script_identifies_actual_failed_host(capsys):
    from legismex.oaxaca_po import OaxacaPoClient

    error = httpx.ConnectError(
        "Name or service not known",
        request=httpx.Request("GET", OaxacaPoClient.LIST_URL),
    )
    with patch.object(OaxacaPoClient, "obtener_ediciones", side_effect=error):
        with pytest.raises(httpx.ConnectError):
            runpy.run_path(str(ROOT / "tests/verify_oaxaca_po.py"), run_name="__main__")
    assert (
        "LEGISMEX_FAILED_HOST=periodicooficial.oaxaca.gob.mx" in capsys.readouterr().out
    )
