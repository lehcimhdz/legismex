from typing import Optional

from pydantic import BaseModel


class MichoacanPoCategoria(BaseModel):
    """A calendar category: YYYY for years, YYYYMM for months, YYYYMMDD for days."""
    cat_id: int
    nombre: str
    tiene_hijos: bool = False


class MichoacanPoArchivo(BaseModel):
    """A single file (PDF) in the Michoacán Periódico Oficial archive."""
    file_id: int
    nombre: str
    url_pdf: str
    anio: Optional[str] = None
    mes: Optional[str] = None
    dia: Optional[str] = None
