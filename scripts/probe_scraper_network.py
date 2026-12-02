"""Bounded, read-only connectivity comparison for the nine failing sources."""

import concurrent.futures
import json
import os
import platform
import re
import socket
import ssl
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlencode, urlsplit

import httpx

BROWSER = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
SOURCES = {
    "guerrero_po": (
        "https://periodicooficial.guerrero.gob.mx/publicaciones/",
        None,
        True,
    ),
    "qroo_po": (
        "http://po.segob.qroo.gob.mx/sitiopo/BusquedaAvanzada.php?"
        + urlencode(
            {
                "Titulo": "",
                "FechaPublicacion": "2026-03-01",
                "FechaPublicacion2": "2026-03-31",
                "IdTipo": "0",
                "IdEpoca": "0",
                "Buscar": "1",
            }
        ),
        None,
        False,
    ),
    "tabasco_po": ("https://tabasco.gob.mx/PeriodicoOficial?page=0", None, False),
    "tlaxcala_po": (
        "https://publicaciones.tlaxcala.gob.mx/indices/2026.php",
        None,
        True,
    ),
    "veracruz": ("https://www.legisver.gob.mx/Inicio.php?p=sesiones", None, False),
    "veracruz_po": (
        "https://editoraveracruz.gob.mx/consulta_publica/funciones_consulta.php",
        {
            "data[action]": "mes_anio_buscar",
            "data[anio]": "2025",
            "data[mes]": "01",
        },
        False,
    ),
    "zacatecas_po": ("https://periodico.zacatecas.gob.mx", None, False),
    "sinaloa_po": (
        "https://strc.transparenciasinaloa.gob.mx/wp-json/tribe/events/v1/events?"
        + urlencode(
            {
                "per_page": 50,
                "page": 1,
                "status": "publish",
                "start_date": "2026-11-01",
                "end_date": "2026-12-01",
            }
        ),
        None,
        False,
    ),
    "sonora_po": (
        "https://boletinoficial.sonora.gob.mx/index.php?option=com_sppagebuilder&view=page&id=100",
        None,
        False,
    ),
}


def details(body):
    title = re.search(r"<title[^>]*>(.*?)</title>", body, re.S | re.I)
    return {
        "title": title.group(1).strip() if title else None,
        "cloudflare_challenge": "cf-chl-" in body or "Just a moment" in body,
        "sucuri_denied": "Sucuri Website Firewall" in body
        or "Access Denied - Sucuri" in body,
        "body_prefix": re.sub(r"\s+", " ", body[:500])[:180],
    }


def probe_httpx(name, source, browser=False):
    url, data, verify = source
    start = time.monotonic()
    result = {
        "source": name,
        "variant": "httpx_browser" if browser else "httpx_original",
    }
    headers = {"User-Agent": BROWSER} if browser else {}
    if name == "sinaloa_po":
        headers.setdefault("User-Agent", "legismex/1.0")
        headers["Accept"] = "application/json"
    if name == "veracruz":
        headers["User-Agent"] = BROWSER
    try:
        with httpx.Client(timeout=8, verify=verify, follow_redirects=True) as client:
            response = client.request(
                "POST" if data else "GET", url, data=data, headers=headers
            )
        result.update(
            {
                "status": response.status_code,
                "bytes": len(response.content),
                "http_version": response.http_version,
                "url": str(response.url),
                "headers": {
                    h: response.headers[h]
                    for h in (
                        "server",
                        "cf-mitigated",
                        "cf-ray",
                        "content-type",
                        "retry-after",
                    )
                    if h in response.headers
                },
                **details(response.text),
            }
        )
    except Exception as exc:
        result.update({"error": type(exc).__name__, "message": str(exc)})
    result["elapsed"] = round(time.monotonic() - start, 3)
    return result


def probe_curl(name, source, variant):
    url, data, verify = source
    with tempfile.TemporaryDirectory() as directory:
        body_path = Path(directory) / "body"
        header_path = Path(directory) / "headers"
        command = [
            "curl",
            "--silent",
            "--show-error",
            "--location",
            "--max-redirs",
            "3",
            "--connect-timeout",
            "8",
            "--max-time",
            "12",
            "--output",
            str(body_path),
            "--dump-header",
            str(header_path),
            "--write-out",
            "%{json}",
        ]
        if not verify:
            command.append("--insecure")  # Reproduce the existing client setting.
        if variant == "curl_ipv4":
            command.append("--ipv4")
        if variant == "curl_tls12":
            command.extend(["--tlsv1.2", "--tls-max", "1.2"])
        if variant == "curl_browser":
            command.extend(["--user-agent", BROWSER])
        elif name == "sinaloa_po":
            command.extend(["--user-agent", "legismex/1.0"])
        if name == "sinaloa_po":
            command.extend(["--header", "Accept: application/json"])
        if data:
            command.extend(["--data", urlencode(data)])
        command.append(url)
        response = subprocess.run(command, capture_output=True, text=True, timeout=15)
        info = json.loads(response.stdout)
        body = body_path.read_text(errors="replace") if body_path.exists() else ""
        headers = (
            header_path.read_text(errors="replace") if header_path.exists() else ""
        )
        return {
            "source": name,
            "variant": variant,
            "status": info.get("http_code"),
            "curl_exit": response.returncode,
            "message": response.stderr.strip(),
            "remote_ip": info.get("remote_ip"),
            "time_dns": info.get("time_namelookup"),
            "time_tcp": info.get("time_connect"),
            "time_tls": info.get("time_appconnect"),
            "time_total": info.get("time_total"),
            "headers": [
                line
                for line in headers.splitlines()
                if re.match(
                    r"(?:HTTP/|server:|cf-mitigated:|cf-ray:|content-type:|retry-after:)",
                    line,
                    re.I,
                )
            ],
            **details(body),
        }


def main():
    directory = Path(os.environ.get("PROBE_OUTPUT", "network-diagnostics"))
    directory.mkdir(parents=True, exist_ok=True)
    addresses = {}
    for name, (url, _, _) in SOURCES.items():
        try:
            addresses[name] = sorted(
                {
                    entry[4][0]
                    for entry in socket.getaddrinfo(
                        urlsplit(url).hostname, None, type=socket.SOCK_STREAM
                    )
                }
            )
        except OSError as exc:
            addresses[name] = str(exc)
    metadata = {
        "python": sys.version,
        "platform": platform.platform(),
        "openssl": ssl.OPENSSL_VERSION,
        "httpx": httpx.__version__,
        "dns": addresses,
        "proxy_env_present": {
            name: bool(os.environ.get(name))
            for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")
        },
    }
    (directory / "metadata.json").write_text(
        json.dumps(metadata, indent=2), encoding="utf-8"
    )
    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        jobs = []
        for name, source in SOURCES.items():
            jobs.extend(
                [
                    pool.submit(probe_httpx, name, source, False),
                    pool.submit(probe_httpx, name, source, True),
                ]
            )
            for variant in ("curl_default", "curl_ipv4", "curl_browser", "curl_tls12"):
                if variant == "curl_tls12" and not source[0].startswith("https:"):
                    continue
                jobs.append(pool.submit(probe_curl, name, source, variant))
        for future in concurrent.futures.as_completed(jobs):
            try:
                result = future.result()
            except Exception as exc:
                result = {"probe_error": str(exc)}
            results.append(result)
            print(json.dumps(result, ensure_ascii=False), flush=True)
    (directory / "results.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
