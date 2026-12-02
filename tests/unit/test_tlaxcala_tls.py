import ssl
from unittest.mock import patch

from legismex.tlaxcala import TlaxcalaClient


def test_default_client_keeps_tls_verification_with_missing_intermediate():
    with patch("legismex.tlaxcala.client.httpx.Client") as client:
        TlaxcalaClient()
    context = client.call_args.kwargs["verify"]
    assert isinstance(context, ssl.SSLContext)
    assert context.check_hostname
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert any(
        ("commonName", "Sectigo Public Server Authentication CA DV R36") in rdn
        for certificate in context.get_ca_certs()
        for rdn in certificate["subject"]
    )


def test_caller_can_still_supply_http_client():
    supplied = object()
    assert TlaxcalaClient(client=supplied)._client is supplied
