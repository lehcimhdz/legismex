"""Public Gaceta Parlamentaria portal of the Guerrero Congress."""

from typing import List, Optional
from urllib.parse import parse_qs, urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup

from legismex.exceptions import DocumentNotFoundError, HTMLParsingError

from .models import GuerreroDocumento, GuerreroGaceta


class GuerreroClient:
    """Read the official replacement at gaceta.congresogro.com.

    The public index exposes the 20 most recent gazettes. Pagination, keyword
    filtering and the returned total refer to that index, not the full archive.
    Older known gazette IDs remain accessible with obtener_documentos().
    """

    BASE_URL = "https://gaceta.congresogro.com/"
    LIST_URL = BASE_URL

    def __init__(self, client: Optional[httpx.Client] = None):
        self._client = (
            client
            if client is not None
            else httpx.Client(follow_redirects=True, timeout=30)
        )

    def _fetch_soup(self, url: str) -> BeautifulSoup:
        response = self._client.get(url)
        response.raise_for_status()
        return BeautifulSoup(response.text, "html.parser")

    @staticmethod
    def _documents(soup: BeautifulSoup) -> List[GuerreroDocumento]:
        documents = []
        for section in soup.select(".gaceta-main .gaceta-section"):
            heading = section.find("h2")
            if heading is None:
                raise HTMLParsingError("Sección de Guerrero sin tipo de documento")
            for article in section.select(".gaceta-item"):
                link = article.select_one("a.gaceta-item-file[href]")
                if link is None:
                    continue
                description = article.select_one(".gaceta-item-action")
                body = article.select_one(".gaceta-item-body")
                documents.append(
                    GuerreroDocumento(
                        tipo=heading.get_text(" ", strip=True),
                        descripcion=description.get_text(" ", strip=True)
                        if description
                        else "",
                        url_pdf=urljoin(GuerreroClient.BASE_URL, link["href"]),
                        contenido=body.get_text(" ", strip=True) if body else None,
                    )
                )
        return documents

    @staticmethod
    def _populate(gazette: GuerreroGaceta, soup: BeautifulSoup, documents: bool):
        title = soup.select_one(".gaceta-doc-title strong")
        published = soup.select_one(".gaceta-doc-title span")
        if title is None or published is None:
            raise DocumentNotFoundError(
                f"No se encontró la gaceta de Guerrero {gazette.id}"
            )
        gazette.nombre = title.get_text(" ", strip=True)
        gazette.fecha = published.get_text(" ", strip=True).removeprefix(
            "Fecha de publicación: "
        )
        if documents:
            gazette.documentos = GuerreroClient._documents(soup)

    def obtener_gacetas(
        self,
        pagina: int = 1,
        limite: int = 20,
        buscar: Optional[str] = None,
        con_documentos: bool = False,
    ) -> tuple[List[GuerreroGaceta], int]:
        """Page/filter the published recent index; total counts that index only."""
        if pagina < 1 or limite < 1:
            raise ValueError("pagina y limite deben ser positivos")
        soup = self._fetch_soup(self.LIST_URL)
        index = soup.select_one(".recent-dates")
        if index is None:
            raise HTMLParsingError("No se encontró el índice reciente de Guerrero")
        gazettes = []
        details = {}
        for link in index.select("a[href]"):
            ids = parse_qs(urlsplit(link["href"]).query).get("gaceta")
            if not ids:
                continue
            gazette = GuerreroGaceta(
                id=int(ids[0]),
                nombre=link.get_text(" ", strip=True),
                fecha="",
                url_detalle=urljoin(self.BASE_URL, link["href"]),
            )
            if "is-active" in link.get("class", []):
                details[gazette.id] = soup
            gazettes.append(gazette)
        if buscar:
            matches = []
            for gazette in gazettes:
                detail = details.get(gazette.id)
                if detail is None:
                    detail = self._fetch_soup(gazette.url_detalle)
                    details[gazette.id] = detail
                self._populate(gazette, detail, con_documentos)
                if buscar.casefold() in gazette.nombre.casefold():
                    matches.append(gazette)
            gazettes = matches
        total = len(gazettes)
        start = (pagina - 1) * limite
        page = gazettes[start : start + limite]
        if not buscar:
            for gazette in page:
                detail = details.get(gazette.id)
                if detail is None:
                    detail = self._fetch_soup(gazette.url_detalle)
                self._populate(gazette, detail, con_documentos)
        return page, total

    def obtener_documentos(self, gaceta_id: int) -> List[GuerreroDocumento]:
        """Read published PDF documents by ID, including older known gazettes."""
        return self._fetch_documentos(f"{self.BASE_URL}?gaceta={gaceta_id}")

    def _fetch_documentos(self, url: str) -> List[GuerreroDocumento]:
        soup = self._fetch_soup(url)
        if soup.select_one(".gaceta-doc-title") is None:
            raise DocumentNotFoundError(
                "No se encontró la gaceta de Guerrero solicitada"
            )
        return self._documents(soup)
