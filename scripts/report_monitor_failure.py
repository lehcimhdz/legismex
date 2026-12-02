"""Maintain one issue for monitor failures instead of opening daily duplicates."""

import os
from pathlib import Path

import httpx

TITLE = "🚨 Alerta: Monitor Diario detectó una caída en un Scraper"
MARKER = "<!-- legismex:monitor-report -->"


def report_failure(client, repository, report, run_url):
    endpoint = f"/repos/{repository}/issues"
    matching = []
    page = 1
    while True:
        response = client.get(
            endpoint, params={"state": "open", "per_page": 100, "page": page}
        )
        response.raise_for_status()
        issues = response.json()
        matching.extend(
            issue
            for issue in issues
            if "pull_request" not in issue and issue["title"] == TITLE
        )
        if len(issues) < 100:
            break
        page += 1

    report_section = f"{MARKER}\n{report.strip()}\n"
    run_link = f"[Ejecución con este diagnóstico]({run_url}). Descarga el artefacto scraper-report para consultar los logs completos."
    if matching:
        # Prefer the existing discussion where contributors are following #163.
        issue = min(matching, key=lambda item: (item["number"] != 163, item["number"]))
        body = issue.get("body") or ""
        if report_section + "\n" in body:
            return "unchanged", issue["number"]
        original = body.split(MARKER, 1)[0].rstrip()
        response = client.patch(
            f"{endpoint}/{issue['number']}",
            json={"body": f"{original}\n\n{report_section}\n{run_link}"},
        )
        response.raise_for_status()
        return "updated", issue["number"]

    response = client.post(
        endpoint,
        json={
            "title": TITLE,
            "body": f"Reporte consolidado del Monitor Diario de Scrapers.\n\n{report_section}\n{run_link}",
            "labels": ["bug"],
        },
    )
    response.raise_for_status()
    return "created", response.json()["number"]


def main():
    report_path = Path("scraper-report/summary.md")
    report = (
        report_path.read_text(encoding="utf-8")
        if report_path.exists()
        else (
            "La auditoría no llegó a generar un reporte. Revisa los pasos de instalación."
        )
    )
    repository = os.environ["GITHUB_REPOSITORY"]
    run_url = f"{os.environ['GITHUB_SERVER_URL']}/{repository}/actions/runs/{os.environ['GITHUB_RUN_ID']}"
    with httpx.Client(
        base_url=os.environ.get("GITHUB_API_URL", "https://api.github.com"),
        headers={
            "Authorization": f"Bearer {os.environ['GH_TOKEN']}",
            "Accept": "application/vnd.github+json",
        },
        timeout=30,
    ) as client:
        action, number = report_failure(client, repository, report, run_url)
    print(f"Monitor issue #{number}: {action}")


if __name__ == "__main__":
    main()
