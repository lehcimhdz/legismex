"""Public digital archive of the Michoacán government."""

import calendar
from datetime import date
from typing import List, Optional
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

from legismex.exceptions import APIResponseError, HTMLParsingError

from .models import MichoacanPoArchivo, MichoacanPoCategoria

MESES = (
    "Enero",
    "Febrero",
    "Marzo",
    "Abril",
    "Mayo",
    "Junio",
    "Julio",
    "Agosto",
    "Septiembre",
    "Octubre",
    "Noviembre",
    "Diciembre",
)


class MichoacanPoClient:
    """Navigate the replacement digital archive by year, month and day.

    The former WP-Filebase host is no longer available. Category identifiers
    now encode YYYY, YYYYMM and YYYYMMDD. Obtain fresh IDs through the public
    navigation methods instead of reusing IDs from the old WordPress tree.
    Month/day categories represent calendar queries and may have no files.
    """

    BASE_URL = "https://periodicooficial.segob.michoacan.gob.mx/periodico/portal/"
    ARCHIVE_URL = urljoin(BASE_URL, "archivo_digital.php")
    AJAX_URL = urljoin(BASE_URL, "ajax_busqueda_archivo_digital.php")
    DETAIL_URL = urljoin(BASE_URL, "ajax_carga_expedientes.php")

    def __init__(self, client: Optional[httpx.Client] = None):
        self._client = (
            client
            if client is not None
            else httpx.Client(follow_redirects=True, timeout=30)
        )
        self._files_by_date = {}

    def obtener_anios(self) -> List[MichoacanPoCategoria]:
        """List years advertised by the official archive, newest first."""
        response = self._client.get(self.ARCHIVE_URL)
        response.raise_for_status()
        soup = BeautifulSoup(response.text, "html.parser")
        selector = soup.select_one("select#anio")
        if selector is None:
            raise HTMLParsingError("No se encontró el selector de años de Michoacán")
        years = {
            int(option["value"])
            for option in selector.select("option[value]")
            if option["value"].isdigit() and 1900 <= int(option["value"]) <= 2100
        }
        return [
            MichoacanPoCategoria(cat_id=year, nombre=str(year), tiene_hijos=True)
            for year in sorted(years, reverse=True)
        ]

    def obtener_meses(self, cat_id_anio: int) -> List[MichoacanPoCategoria]:
        """Return calendar month categories for a year (YYYY), newest first."""
        if not 1900 <= cat_id_anio <= 2100:
            raise ValueError("Obtén un cat_id de año nuevo mediante obtener_anios()")
        today = date.today()
        last = today.month if cat_id_anio == today.year else 12
        return [
            MichoacanPoCategoria(
                cat_id=cat_id_anio * 100 + month,
                nombre=MESES[month - 1],
                tiene_hijos=True,
            )
            for month in range(last, 0, -1)
        ]

    def obtener_dias(self, cat_id_mes: int) -> List[MichoacanPoCategoria]:
        """Return calendar day categories for a month (YYYYMM), newest first."""
        year, month = divmod(cat_id_mes, 100)
        date(year, month, 1)  # Validate caller-supplied IDs.
        last = calendar.monthrange(year, month)[1]
        today = date.today()
        if (year, month) == (today.year, today.month):
            last = today.day
        return [
            MichoacanPoCategoria(
                cat_id=cat_id_mes * 100 + day,
                nombre=str(day),
                tiene_hijos=True,
            )
            for day in range(last, 0, -1)
        ]

    def _day_files(self, day: date) -> List[MichoacanPoArchivo]:
        if day in self._files_by_date:
            return self._files_by_date[day]
        response = self._client.post(self.AJAX_URL, data={"fecha": day.isoformat()})
        response.raise_for_status()
        rows = response.json()
        if not isinstance(rows, list) or len(rows) % 8:
            raise APIResponseError(
                "Formato inesperado del archivo digital de Michoacán"
            )
        if len(rows) >= 500 * 8:
            raise APIResponseError(
                "Michoacán alcanzó el límite de resultados diarios; la respuesta podría estar incompleta"
            )
        files = []
        seen = set()
        for offset in range(0, len(rows), 8):
            button = BeautifulSoup(rows[offset + 5], "html.parser").find("a")
            if button is None:
                raise HTMLParsingError(
                    "No se encontró el identificador de la publicación de Michoacán"
                )
            call = button.get("onclick", "")
            try:
                file_id = int(call.partition("mostrarModalFicha(")[2].partition(")")[0])
            except ValueError as exc:
                raise HTMLParsingError("Identificador de Michoacán no válido") from exc
            if file_id in seen:
                continue
            detail = self._client.post(self.DETAIL_URL, data={"archivoDir": file_id})
            detail.raise_for_status()
            record = detail.json()
            if not isinstance(record, dict) or not record.get("periodico_url"):
                raise APIResponseError(
                    "La publicación de Michoacán no contiene un enlace PDF"
                )
            if record.get("fecha_publicacion") != day.isoformat():
                raise APIResponseError(
                    "Michoacán devolvió una publicación de una fecha distinta a la solicitada"
                )
            files.append(
                MichoacanPoArchivo(
                    file_id=file_id,
                    nombre=record["nombre"],
                    # The encrypted query is opaque: preserve '+' and '/' verbatim,
                    # just as the portal's PDF iframe does.
                    url_pdf=urljoin(self.BASE_URL, "pdfperiodico.php")
                    + "?"
                    + record["periodico_url"],
                    anio=str(day.year),
                    mes=MESES[day.month - 1],
                    dia=str(day.day),
                )
            )
            seen.add(file_id)
        self._files_by_date[day] = files
        return files

    def obtener_archivos(
        self,
        cat_id: int,
        anio: Optional[str] = None,
        mes: Optional[str] = None,
        dia: Optional[str] = None,
    ) -> List[MichoacanPoArchivo]:
        """List files directly under a day (YYYYMMDD).

        Year/month categories contain day categories, with no direct files.
        """
        if 1900 <= cat_id <= 2100:
            return []
        if len(str(cat_id)) == 6:
            year, month = divmod(cat_id, 100)
            date(year, month, 1)
            return []
        year, month_day = divmod(cat_id, 10000)
        month, day = divmod(month_day, 100)
        return [
            item.model_copy(
                update={
                    "anio": anio or item.anio,
                    "mes": mes or item.mes,
                    "dia": dia or item.dia,
                }
            )
            for item in self._day_files(date(year, month, day))
        ]

    def obtener_archivos_por_fecha(
        self,
        anio: int,
        mes: Optional[str] = None,
    ) -> List[MichoacanPoArchivo]:
        """List complete PDFs for a year or a Spanish month name.

        Query individual dates because the portal truncates broad year searches
        at 500 results. Errors propagate instead of returning a partial archive.
        """
        if mes is not None and mes.casefold() not in {
            name.casefold() for name in MESES
        }:
            raise ValueError("mes debe ser un nombre de mes en español")
        months = self.obtener_meses(anio)
        if mes:
            months = [
                month for month in months if month.nombre.casefold() == mes.casefold()
            ]
        files = []
        for month in months:
            for day in self.obtener_dias(month.cat_id):
                files.extend(self.obtener_archivos(day.cat_id))
        return files
