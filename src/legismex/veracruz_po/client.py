import json
import urllib.parse
from typing import List, Union

import httpx
from bs4 import BeautifulSoup

from legismex.exceptions import APIResponseError, HTMLParsingError, wrap_httpx_errors

from .models import VeracruzPoEdicion


class VeracruzPoClient:
    """Cliente para interactuar con la Gaceta Oficial del Estado de Veracruz (Periódico Oficial)."""

    BASE_URL = "https://editoraveracruz.gob.mx/consulta_publica/funciones_consulta.php"
    PDF_BASE_URL = "https://editoraveracruz.gob.mx/gacetas/"

    def __init__(self, **kwargs):
        # Backward-compat: ignora ``use_async`` si lo pasa código viejo.
        kwargs.pop("use_async", None)

        self.client_kwargs = {
            "verify": False,
            "follow_redirects": True,
            "timeout": 30.0,
            **kwargs,
        }

    def _parse(self, html: str) -> List[VeracruzPoEdicion]:
        """Extrae las ediciones del Periódico Oficial del HTML retornado por el API."""
        soup = BeautifulSoup(html, "lxml")
        if soup.find(
            "meta",
            attrs={"http-equiv": lambda value: value and value.lower() == "refresh"},
        ):
            raise HTMLParsingError(
                "El endpoint de Veracruz devolvió una redirección HTML en lugar "
                "del archivo de gacetas. Consulta https://editoraveracruz.gob.mx/consulta_publica/"
            )
        ediciones = []

        for article in soup.select("article.gaceta-reciente"):
            call = article.get("onclick", "")
            arguments = call.partition("verPdf(")[2].rsplit(")", 1)[0]
            try:
                filename, year, month, _, _, kind, *extra = json.loads(
                    "[" + arguments + "]"
                )
                if kind == "sistema":
                    params = {"id": extra[0]}
                elif kind == "historica":
                    params = {"val": filename, "anio": year, "mes": month}
                else:
                    raise ValueError("Unknown consultation type")
                fecha = article.select_one(".gaceta-fecha")
                ediciones.append(
                    VeracruzPoEdicion(
                        nombre=filename.removesuffix(".pdf"),
                        fecha_textual=fecha.get_text(strip=True) if fecha else "",
                        url_pdf="https://editoraveracruz.gob.mx/sigav2/front/views/cargar_pdf.php?"
                        + urllib.parse.urlencode(params),
                    )
                )
            except (ValueError, TypeError, IndexError) as exc:
                raise HTMLParsingError(
                    "No se pudo interpretar la edición de Veracruz"
                ) from exc

        for article in soup.find_all("article", class_="cardGacetaHistorica"):
            data_id = article.get("data-id")
            if not data_id:
                continue

            # Extract plain text content for the name e.g "Gac2024-001 Lunes 01.pdf"
            nombre_raw = article.text.strip()

            # Clean up trailing .pdf if present (for accurate `fecha_textual` display)
            nombre = (
                nombre_raw[:-4] if nombre_raw.lower().endswith(".pdf") else nombre_raw
            )

            # The name is usually "GacYYYY-XXX Day DD [TOMO Ext]"
            # So the date part is basically the "Day DD" part
            parts = nombre.split(" ")
            fecha_textual = ""
            if len(parts) >= 3:
                fecha_textual = f"{parts[1]} {parts[2]}"
            elif len(parts) == 2:
                fecha_textual = parts[1]

            # The URL uses urllib.parse.quote() for spaces to become %20
            # Ensure "Gac2024-001 Lunes 01.pdf" turns into "Gac2024-001%20Lunes%2001.pdf"
            pdf_path_quoted = urllib.parse.quote(data_id)
            url_pdf = f"{self.PDF_BASE_URL}{pdf_path_quoted}"

            ediciones.append(
                VeracruzPoEdicion(
                    nombre=nombre, fecha_textual=fecha_textual, url_pdf=url_pdf
                )
            )

        return ediciones

    def _parse_response(self, response: httpx.Response) -> List[VeracruzPoEdicion]:
        try:
            payload = response.json()
        except ValueError as exc:
            raise APIResponseError("La consulta de Veracruz no devolvió JSON") from exc
        if not isinstance(payload, dict) or str(payload.get("status")) != "200":
            raise APIResponseError(f"La consulta de Veracruz falló: {payload}")
        html = payload.get("data")
        if not isinstance(html, str):
            raise APIResponseError(
                "La consulta de Veracruz no incluyó el HTML de ediciones"
            )
        return self._parse(html)

    def obtener_ediciones(
        self, anio: Union[int, str], mes: Union[int, str]
    ) -> List[VeracruzPoEdicion]:
        """Obtiene las publicaciones de la Gaceta Oficial de Veracruz para un año y mes (1-12)."""
        mes_str = str(mes).zfill(2)
        anio_str = str(anio)
        data = {
            "data[action]": "mes_anio_buscar",
            "data[anio]": anio_str,
            "data[mes]": mes_str,
        }

        with (
            httpx.Client(**self.client_kwargs) as client,
            wrap_httpx_errors(self.BASE_URL),
        ):
            response = client.post(self.BASE_URL, data=data)
            response.raise_for_status()
            return self._parse_response(response)

    async def a_obtener_ediciones(
        self, anio: Union[int, str], mes: Union[int, str]
    ) -> List[VeracruzPoEdicion]:
        """Versión asíncrona de :meth:`obtener_ediciones`."""
        mes_str = str(mes).zfill(2)
        anio_str = str(anio)
        data = {
            "data[action]": "mes_anio_buscar",
            "data[anio]": anio_str,
            "data[mes]": mes_str,
        }

        async with httpx.AsyncClient(**self.client_kwargs) as client:
            with wrap_httpx_errors(self.BASE_URL):
                response = await client.post(self.BASE_URL, data=data)
                response.raise_for_status()
                return self._parse_response(response)

    # Backward-compat: nombre anterior (mantener referencias existentes que vivían en el codebase).
    aobtener_ediciones = a_obtener_ediciones
