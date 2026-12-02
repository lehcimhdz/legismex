#!/usr/bin/env python3
import argparse
import glob
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

# Remove this exception once the provider's DNS outage tracked in #163 is resolved.
OAXACA_DNS_ISSUE = "https://github.com/lehcimhdz/legismex/issues/163"


def print_header(text):
    print(f"\n{'=' * 60}")
    print(f"{text.center(60)}")
    print(f"{'=' * 60}")


def _failure_kind(output):
    """Classify provider failures without treating them as successful checks."""
    if "Traceback (most recent call last):" in output:
        # A previous exception or a printed diagnostic must not hide the final
        # programming error that actually terminated the verification script.
        traceback = output.rsplit("Traceback (most recent call last):", 1)[1]
        # HTTPStatusError includes a second line linking to status-code docs.
        # Inspect the exception header, not that trailing explanatory line.
        header = re.search(r"^[A-Za-z_][\w.]*:.*$", traceback, re.MULTILINE)
        output = header.group(0) if header else traceback.rstrip().splitlines()[-1]
    if "CERTIFICATE_VERIFY_FAILED" in output:
        return "tls"
    if any(
        message in output
        for message in (
            "Name or service not known",
            "nodename nor servname",
            "getaddrinfo failed",
        )
    ):
        return "dns"
    status = re.search(r"(?:error '|HTTP )(\d{3})", output)
    if status:
        return "http_" + status.group(1)
    if any(
        message in output
        for message in (
            "TimeoutExpired",
            "ConnectTimeout",
            "ReadTimeout",
            "WriteTimeout",
            "PoolTimeout",
        )
    ):
        return "timeout"
    if "ConnectError" in output or "LegismexConnectionError" in output:
        return "connection"
    return "script"


def _known_source_unavailable(script_path, output):
    """Only Oaxaca PO's known terminal DNS connection error is non-blocking."""
    if os.path.basename(script_path) != "verify_oaxaca_po.py":
        return False
    final_line = output.rstrip().splitlines()[-1] if output.strip() else ""
    return (
        final_line.startswith("httpx.ConnectError:")
        and _failure_kind(final_line) == "dns"
        and "LEGISMEX_FAILED_HOST=periodicooficial.oaxaca.gob.mx" in output.splitlines()
    )


def _text(output):
    # TimeoutExpired may contain bytes even with text=True.
    return (
        output.decode("utf-8", errors="replace")
        if isinstance(output, bytes)
        else (output or "")
    )


def _run_script_once(script_path):
    """Ejecuta un script y devuelve True si fue exitoso (código 0)."""
    print(f"Buscando lanzar -> {os.path.basename(script_path)}", end="... ", flush=True)
    start_time = time.time()

    try:
        # Capturamos la salida para no inundar la terminal a menos que haya error
        result = subprocess.run(
            [sys.executable, script_path],
            capture_output=True,
            text=True,
            timeout=60,  # Timeout de 60s por script
        )
        elapsed = time.time() - start_time

        if result.returncode == 0:
            print(f"✅ OK ({elapsed:.1f}s)")
            return True, result.stdout
        else:
            print(f"❌ ERROR ({elapsed:.1f}s)")
            print("-" * 40)
            diagnostics = (result.stdout + result.stderr).strip()
            print(diagnostics)
            print("-" * 40)
            return False, diagnostics

    except subprocess.TimeoutExpired as exc:
        print("⏱️  TIMEOUT (Tomó más de 60s)")
        diagnostics = (_text(exc.stdout) + _text(exc.stderr)).strip()
        print(diagnostics)
        return False, diagnostics + "\nTimeoutExpired: exceeded 60 seconds"
    except Exception as e:
        print(f"🔥 FALLO DE EJECUCIÓN: {e}")
        return False, str(e)


def run_script(script_path, retries=0, attempts=None):
    """Retry transient provider failures, retaining diagnostics from every attempt."""
    if not 0 <= retries <= 3:
        raise ValueError("retries debe estar entre 0 y 3")
    outputs = []
    for attempt in range(retries + 1):
        success, output = _run_script_once(script_path)
        outputs.append(f"=== Intento {attempt + 1} ===\n{output}")
        kind = _failure_kind(output)
        if attempts is not None:
            attempts.append({"success": success, "cause": "" if success else kind})
        transient = kind in ("timeout", "connection") or kind.startswith("http_5")
        if success or not transient or attempt == retries:
            return success, "\n\n".join(outputs)
        print(f"Reintentando {os.path.basename(script_path)} ({attempt + 1}/{retries})")
        time.sleep(2**attempt)


def _write_report(report_dir, results):
    directory = Path(report_dir)
    directory.mkdir(parents=True, exist_ok=True)
    rows = [
        "# Auditoría de scrapers",
        "",
        f"Correctas: {sum(r['status'] == 'ok' for r in results)} · "
        f"Fuentes no disponibles: {sum(r['status'] == 'unavailable' for r in results)} · "
        f"Fallos: {sum(r['status'] == 'fail' for r in results)}",
        "",
        "| Script | Resultado | Causa | Intentos | Seguimiento |",
        "| --- | --- | --- | --- | --- |",
    ]
    for result in results:
        tracking = (
            f"[#163]({result['tracking_issue']})"
            if result.get("tracking_issue")
            else ""
        )
        rows.append(
            f"| {result['script']} | {result['status']} | {result['cause']} | {result['attempts']} | {tracking} |"
        )
    (directory / "summary.md").write_text("\n".join(rows) + "\n", encoding="utf-8")
    (directory / "summary.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def main():
    parser = argparse.ArgumentParser(description="Unificador de Pruebas Legismex 🇲🇽")
    parser.add_argument(
        "--estado",
        type=str,
        help="Nombre del estado a verificar (ej. 'oaxaca', 'nuevoleon').",
    )
    parser.add_argument(
        "--modulo",
        type=str,
        choices=["congreso", "po"],
        help="Verificar solo el 'congreso' o el 'po' del estado.",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="CUIDADO: Ejecuta las pruebas de TODOS los estados (puede demorar minutos).",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Muestra la salida completa de los scripts exitosos.",
    )
    parser.add_argument(
        "--retries",
        type=int,
        default=0,
        help="Reintentos por fallos transitorios de conexión (por defecto 0).",
    )
    parser.add_argument(
        "--report-dir", help="Directorio para logs completos y resumen JSON/Markdown."
    )

    args = parser.parse_args()
    if not 0 <= args.retries <= 3:
        parser.error("--retries debe estar entre 0 y 3")

    if not (args.estado or args.all):
        parser.print_help()
        sys.exit(1)

    # Buscar archivos de prueba
    test_dir = os.path.join(os.path.dirname(__file__), "tests")

    if not os.path.exists(test_dir):
        print(f"Error: No se encontró el directorio de pruebas: {test_dir}")
        sys.exit(1)

    pattern = "verify_*.py"
    if args.estado:
        if args.modulo:
            pattern = f"verify_{args.estado.lower()}_{args.modulo}.py"
        else:
            pattern = f"verify_{args.estado.lower()}*.py"

    search_path = os.path.join(test_dir, pattern)
    scripts = sorted(s for s in glob.glob(search_path) if "verify_all.py" not in s)

    if not scripts:
        print(f"⚠️  No se encontraron pruebas para el patrón: {pattern}")
        sys.exit(1)

    print_header(f"🤖 Ejecutando Verificaciones Legismex ({len(scripts)} scripts)")

    resultados = {"ok": 0, "unavailable": 0, "fail": 0}
    failed_scripts = []
    report = []
    report_dir = Path(args.report_dir) if args.report_dir else None
    if report_dir:
        report_dir.mkdir(parents=True, exist_ok=True)

    for script in scripts:
        attempts = []
        success, output = run_script(script, retries=args.retries, attempts=attempts)
        result = {
            "script": os.path.basename(script),
            "status": "ok" if success else "fail",
            "cause": attempts[-1]["cause"],
            "attempts": len(attempts),
        }
        if not success and _known_source_unavailable(script, output):
            result["status"] = "unavailable"
            result["tracking_issue"] = OAXACA_DNS_ISSUE
            print(
                "::warning title=Oaxaca PO no disponible::"
                "El proveedor sigue sin resolver por DNS. "
                f"La consulta diaria se mantiene; seguimiento en {OAXACA_DNS_ISSUE}"
            )
        report.append(result)
        if report_dir:
            (report_dir / (result["script"] + ".log")).write_text(
                output, encoding="utf-8"
            )
            _write_report(report_dir, report)
        resultados[result["status"]] += 1
        if success:
            if args.verbose:
                print(output)
        elif result["status"] == "fail":
            failed_scripts.append(os.path.basename(script))

    print_header("📊 RESUMEN FINAL")
    print(f"Total ejecutados: {len(scripts)}")
    print(f"✅ Exitosos: {resultados['ok']}")
    print(f"⚠️ Fuentes no disponibles: {resultados['unavailable']}")
    print(f"❌ Fallidos: {resultados['fail']}")

    if failed_scripts:
        print("\nScripts con fallos:")
        for fs in failed_scripts:
            print(f"  - {fs}")

        sys.exit(1)
    elif resultados["unavailable"]:
        print(
            f"\nAuditoría completada con advertencias. Seguimiento: {OAXACA_DNS_ISSUE}"
        )
        sys.exit(0)
    else:
        print("\n🎉 ¡Todo parece funcionar correctamente!")
        sys.exit(0)


if __name__ == "__main__":
    main()
