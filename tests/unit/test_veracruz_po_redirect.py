import httpx
import pytest

from legismex.exceptions import HTMLParsingError
from legismex.veracruz_po import VeracruzPoClient


@pytest.mark.parametrize("asynchronous", [False, True])
async def test_portal_migration_is_reported_instead_of_empty_success(asynchronous):
    def handler(request):
        return httpx.Response(
            200,
            json={
                "status": 200,
                "data": '<meta http-equiv="refresh" content="0;URL=https://editoraveracruz.gob.mx">',
            },
        )

    client = VeracruzPoClient(transport=httpx.MockTransport(handler))
    with pytest.raises(HTMLParsingError, match="redirección HTML"):
        if asynchronous:
            await client.a_obtener_ediciones(2025, 1)
        else:
            client.obtener_ediciones(2025, 1)
