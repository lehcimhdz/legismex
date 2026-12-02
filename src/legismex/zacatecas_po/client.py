import json
import re
from datetime import date
from typing import List, Optional
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

from legismex.exceptions import HTMLParsingError

from .models import ZacatecasPoPublicacion


class ZacatecasPoClient:
    """Cliente para interactuar con la API del Periódico Oficial del Estado de Zacatecas (POEZ)."""

    BASE_URL = "https://periodico.zacatecas.gob.mx"

    def __init__(self, **kwargs):
        self.client_kwargs = {
            "timeout": 30.0,
            "verify": False,  # Frecuentes problemas SSL en sitios gubernamentales
            "follow_redirects": True,
            **kwargs,
        }

    def _parsear_lista(self, json_data: dict) -> List[ZacatecasPoPublicacion]:
        """Convierte la respuesta JSON en una lista de modelos Pydantic."""
        docs = json_data.get("Documentos", [])
        return [ZacatecasPoPublicacion.model_validate(doc) for doc in docs]

    @staticmethod
    def _parse_calendar(
        html: str, start: str, end: str
    ) -> List[ZacatecasPoPublicacion]:
        """Read the public calendar used by the replacement government portal."""
        if date.fromisoformat(start) > date.fromisoformat(end):
            raise ValueError("fecha_inicial debe ser anterior a fecha_final")
        soup = BeautifulSoup(html, "html.parser")
        for script in soup.find_all("script"):
            match = re.search(
                r"window\.portalCalendar\s*=\s*JSON\.parse\('(.+?)'\)",
                script.get_text(),
                re.S,
            )
            if match:
                try:
                    calendar = json.loads(json.loads('"' + match.group(1) + '"'))
                    publications = []
                    for day, documents in calendar.items():
                        if not start <= day <= end:
                            continue
                        for document in documents:
                            if document["type"] != "ordinary":
                                continue
                            publications.append(
                                ZacatecasPoPublicacion(
                                    objectId=str(document["id"]),
                                    fechaPublicacion=day.replace("-", "/"),
                                    titulo=document.get("title")
                                    or f"Edición ordinaria No. {document['edition']}",
                                    volumen=str(document["edition"]),
                                    # /ver is an HTML viewer; its published
                                    # /archivo sibling serves the actual PDF.
                                    document_url=urljoin(document["url"], "archivo"),
                                )
                            )
                    return sorted(publications, key=lambda item: item.fecha_publicacion)
                except (ValueError, KeyError, TypeError, AttributeError) as exc:
                    raise HTMLParsingError(
                        "El calendario de Zacatecas tiene un formato inesperado"
                    ) from exc
        raise HTMLParsingError("No se encontró el calendario público de Zacatecas")

    def _post_request(self, endpoint: str, data: dict) -> List[ZacatecasPoPublicacion]:
        """Ejecuta una petición POST (application/x-www-form-urlencoded)."""
        url = f"{self.BASE_URL}{endpoint}"
        with httpx.Client(**self.client_kwargs) as client:
            resp = client.post(url, data=data)
            resp.raise_for_status()
            return self._parsear_lista(resp.json())

    def _get_request(self, endpoint: str) -> List[ZacatecasPoPublicacion]:
        """Ejecuta una petición GET."""
        url = f"{self.BASE_URL}{endpoint}"
        with httpx.Client(**self.client_kwargs) as client:
            resp = client.get(url)
            resp.raise_for_status()
            return self._parsear_lista(resp.json())

    async def _a_post_request(
        self, endpoint: str, data: dict
    ) -> List[ZacatecasPoPublicacion]:
        """Versión asíncrona de _post_request."""
        url = f"{self.BASE_URL}{endpoint}"
        async with httpx.AsyncClient(**self.client_kwargs) as client:
            resp = await client.post(url, data=data)
            resp.raise_for_status()
            return self._parsear_lista(resp.json())

    async def _a_get_request(self, endpoint: str) -> List[ZacatecasPoPublicacion]:
        """Versión asíncrona de _get_request."""
        url = f"{self.BASE_URL}{endpoint}"
        async with httpx.AsyncClient(**self.client_kwargs) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            return self._parsear_lista(resp.json())

    # --- Métodos Públicos Síncronos ---

    def obtener_ediciones(
        self, fecha_inicial: str, fecha_final: str
    ) -> List[ZacatecasPoPublicacion]:
        """Obtiene periódicos ordinarios en un rango de fechas (YYYY-MM-DD)."""
        with httpx.Client(**self.client_kwargs) as client:
            response = client.get(self.BASE_URL)
            response.raise_for_status()
            return self._parse_calendar(response.text, fecha_inicial, fecha_final)

    def buscar_suplementos(
        self, titulo: Optional[str] = None
    ) -> List[ZacatecasPoPublicacion]:
        """Obtiene los suplementos. Filtra por título si se proporciona."""
        if titulo:
            return self._post_request("/busqueda/suplementos", {"titulo": titulo})
        return self._get_request("/obtener/suplementos")

    def buscar_leyes(
        self, descripcion: Optional[str] = None
    ) -> List[ZacatecasPoPublicacion]:
        """Obtiene las leyes. Filtra por descripción si se proporciona."""
        if descripcion:
            return self._post_request("/busqueda/leyes", {"descripcion": descripcion})
        return self._get_request("/obtener/leyes")

    def obtener_reglamentos(self) -> List[ZacatecasPoPublicacion]:
        """Obtiene el listado de reglamentos estatales."""
        return self._get_request("/obtener/reglamentosestatales")

    def obtener_codigos(self) -> List[ZacatecasPoPublicacion]:
        """Obtiene el listado de códigos del estado."""
        return self._get_request("/obtener/codigos")

    # --- Métodos Públicos Asíncronos ---

    async def a_obtener_ediciones(
        self, fecha_inicial: str, fecha_final: str
    ) -> List[ZacatecasPoPublicacion]:
        async with httpx.AsyncClient(**self.client_kwargs) as client:
            response = await client.get(self.BASE_URL)
            response.raise_for_status()
            return self._parse_calendar(response.text, fecha_inicial, fecha_final)

    async def a_buscar_suplementos(
        self, titulo: Optional[str] = None
    ) -> List[ZacatecasPoPublicacion]:
        if titulo:
            return await self._a_post_request(
                "/busqueda/suplementos", {"titulo": titulo}
            )
        return await self._a_get_request("/obtener/suplementos")

    async def a_buscar_leyes(
        self, descripcion: Optional[str] = None
    ) -> List[ZacatecasPoPublicacion]:
        if descripcion:
            return await self._a_post_request(
                "/busqueda/leyes", {"descripcion": descripcion}
            )
        return await self._a_get_request("/obtener/leyes")

    async def a_obtener_reglamentos(self) -> List[ZacatecasPoPublicacion]:
        return await self._a_get_request("/obtener/reglamentosestatales")

    async def a_obtener_codigos(self) -> List[ZacatecasPoPublicacion]:
        return await self._a_get_request("/obtener/codigos")
