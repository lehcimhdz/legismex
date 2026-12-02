import json
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs

import httpx
import pytest

from legismex.exceptions import APIResponseError, HTMLParsingError
from legismex.guerrero import GuerreroClient
from legismex.michoacan_po import MichoacanPoClient
from legismex.veracruz_po import VeracruzPoClient
from legismex.zacatecas_po import ZacatecasPoClient
from legismex.zacatecas_po.models import ZacatecasPoPublicacion

FIXTURES = Path(__file__).parent / "fixtures"


def test_guerrero_recent_index_paginates_and_fetches_full_metadata():
    html = (FIXTURES / "guerrero_current.html").read_text()
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(200, text=html)

    with httpx.Client(transport=httpx.MockTransport(handler)) as transport:
        client = GuerreroClient(client=transport)
        gazettes, total = client.obtener_gacetas(limite=1, con_documentos=True)
        assert total == 2
        assert len(gazettes) == 1
        assert gazettes[0].id == 296
        assert "01 DE DICIEMBRE DE 2026" in gazettes[0].nombre
        assert gazettes[0].fecha == "2026-12-01 14:19:00"
        assert len(gazettes[0].documentos) == 2
        assert gazettes[0].documentos[0].url_pdf.endswith(".pdf")
        assert calls == [GuerreroClient.BASE_URL]

        page, total = client.obtener_gacetas(pagina=2, limite=1)
        assert total == 2
        assert page[0].id == 297
        assert page[0].documentos == []
        assert calls[-1] == "https://gaceta.congresogro.com/?gaceta=297"


def test_guerrero_rejects_missing_index():
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, text="maintenance"))
    ) as transport:
        with pytest.raises(HTMLParsingError):
            GuerreroClient(client=transport).obtener_gacetas()


def test_guerrero_preserves_http_failures():
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(403))
    ) as transport:
        with pytest.raises(httpx.HTTPStatusError):
            GuerreroClient(client=transport).obtener_gacetas()


@pytest.fixture
def michoacan_today(monkeypatch):
    class Today(date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 1)

    monkeypatch.setattr("legismex.michoacan_po.client.date", Today)


def michoacan_row(file_id):
    return [
        "Título resumido",
        "01-12-2026",
        "Organismo",
        "Sección",
        "vigente",
        f'<a onclick="mostrarModalFicha({file_id});">Ficha</a>',
        "",
        "",
    ]


def test_michoacan_new_tree_fetches_full_pdf_records_and_caches_dates(michoacan_today):
    calls = []

    def handler(request):
        calls.append(request)
        params = parse_qs(request.content.decode())
        if request.method == "GET":
            return httpx.Response(
                200, text=(FIXTURES / "michoacan_po_current.html").read_text()
            )
        if request.url.path.endswith("ajax_busqueda_archivo_digital.php"):
            assert params == {"fecha": ["2026-12-01"]}
            return httpx.Response(200, json=michoacan_row(63098))
        assert params == {"archivoDir": ["63098"]}
        return httpx.Response(
            200,
            json={
                "nombre": "Título completo",
                "fecha_publicacion": "2026-12-01",
                "periodico_url": "opaque+token/=",
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as transport:
        client = MichoacanPoClient(client=transport)
        assert client.obtener_anios()[0].cat_id == 2026
        month = client.obtener_meses(2026)[0]
        assert month.nombre == "Diciembre"
        day = client.obtener_dias(month.cat_id)[0]
        assert day.cat_id == 20261201
        records = client.obtener_archivos(day.cat_id)
        assert records[0].nombre == "Título completo"
        assert records[0].url_pdf == client.BASE_URL + "pdfperiodico.php?opaque+token/="
        assert records[0].anio == "2026"
        assert records[0].mes == "Diciembre"
        assert records[0].dia == "1"
        assert client.obtener_archivos_por_fecha(2026, "diciembre") == records
        assert len(calls) == 3


def test_michoacan_detail_failure_does_not_cache_partial_files(michoacan_today):
    def handler(request):
        if request.url.path.endswith("ajax_busqueda_archivo_digital.php"):
            return httpx.Response(200, json=michoacan_row(1) + michoacan_row(2))
        if parse_qs(request.content.decode())["archivoDir"] == ["2"]:
            return httpx.Response(503)
        return httpx.Response(
            200,
            json={
                "nombre": "Documento",
                "fecha_publicacion": "2026-12-01",
                "periodico_url": "token",
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as transport:
        client = MichoacanPoClient(client=transport)
        with pytest.raises(httpx.HTTPStatusError):
            client.obtener_archivos_por_fecha(2026, "Diciembre")
        assert client._files_by_date == {}


def test_michoacan_rejects_truncated_daily_search(michoacan_today):
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json=michoacan_row(1) * 500)
        )
    ) as transport:
        with pytest.raises(APIResponseError, match="límite"):
            MichoacanPoClient(client=transport).obtener_archivos(20261201)


@pytest.mark.parametrize("asynchronous", [False, True])
async def test_veracruz_new_historical_endpoint_and_pdf_url(asynchronous):
    def handler(request):
        assert str(request.url) == VeracruzPoClient.BASE_URL
        assert parse_qs(request.content.decode()) == {
            "data[action]": ["mes_anio_buscar"],
            "data[anio]": ["2025"],
            "data[mes]": ["01"],
        }
        return httpx.Response(
            200,
            json={
                "status": 200,
                "data": (FIXTURES / "veracruz_po_current.html").read_text(),
            },
        )

    client = VeracruzPoClient(transport=httpx.MockTransport(handler))
    records = (
        await client.a_obtener_ediciones(2025, 1)
        if asynchronous
        else client.obtener_ediciones(2025, 1)
    )
    assert len(records) == 1
    assert records[0].nombre == "Gac2025-001 Miercoles 01"
    query = parse_qs(httpx.URL(records[0].url_pdf).query.decode())
    assert query == {
        "val": ["Gac2025-001 Miercoles 01.pdf"],
        "anio": ["2025"],
        "mes": ["1"],
    }


def test_veracruz_api_failure_is_not_empty_success():
    client = VeracruzPoClient(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json={"status": 500, "message": "error"})
        )
    )
    with pytest.raises(APIResponseError):
        client.obtener_ediciones(2025, 1)


@pytest.mark.parametrize("asynchronous", [False, True])
async def test_zacatecas_current_calendar_filters_dates_and_ordinary_editions(
    asynchronous,
):
    def handler(request):
        assert request.method == "GET"
        assert str(request.url) == ZacatecasPoClient.BASE_URL
        return httpx.Response(
            200, text=(FIXTURES / "zacatecas_po_current.html").read_text()
        )

    client = ZacatecasPoClient(transport=httpx.MockTransport(handler))
    records = (
        await client.a_obtener_ediciones("2026-11-25", "2026-11-28")
        if asynchronous
        else client.obtener_ediciones("2026-11-25", "2026-11-28")
    )
    assert len(records) == 2
    assert [item.fecha_publicacion for item in records] == ["2026/11/25", "2026/11/28"]
    assert all(
        "/publicaciones/" in item.url_pdf and item.url_pdf.endswith("/archivo")
        for item in records
    )
    assert "document_url" not in records[0].model_dump()


def test_zacatecas_legacy_pdf_urls_still_work_for_legacy_records():
    record = ZacatecasPoPublicacion(objectId="legacy-id", fechaPublicacion="2025/01/01")
    assert record.url_pdf.endswith("/visualizar/legacy-id")


def test_zacatecas_missing_calendar_is_not_empty_success():
    with pytest.raises(HTMLParsingError):
        ZacatecasPoClient._parse_calendar(
            "<html>maintenance</html>", "2026-01-01", "2026-12-01"
        )
