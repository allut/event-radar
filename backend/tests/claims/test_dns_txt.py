"""Unit tests for app/claims/dns_txt.py (#412) — DNS-TXT domain-control
check success/failure over DNS-over-HTTPS."""

import httpx
import pytest

from app.claims.dns_txt import claim_dns_record_name, verify_dns_txt_token
from app.constants.claims import (
    CLAIM_DNS_DOH_URL,
    CLAIM_DNS_TXT_RECORD_LABEL,
    CLAIM_DNS_VERIFICATION_MECHANISMS,
)
from app.ingestion.http_client import UnreadableBodyError
from tests.http_responses import json_response


class TestVerifyDnsTxtToken:
    @pytest.mark.asyncio
    async def test_token_present_in_txt_answer_returns_true(self):
        token = "er-verify-abc123"

        async def handler(request):
            assert str(request.url).startswith(CLAIM_DNS_DOH_URL)
            assert (
                request.url.params["name"]
                == f"{CLAIM_DNS_TXT_RECORD_LABEL}.kumu.ekm.ee"
            )
            assert request.url.params["type"] == "TXT"
            return httpx.Response(
                200, json={"Answer": [{"type": 16, "data": f'"{token}"'}]}
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            result = await verify_dns_txt_token(client, "kumu.ekm.ee", token)

        assert result is True

    @pytest.mark.asyncio
    async def test_no_matching_txt_record_returns_false(self):
        async def handler(request):
            return httpx.Response(
                200, json={"Answer": [{"type": 16, "data": '"unrelated"'}]}
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            result = await verify_dns_txt_token(
                client, "concert.ee", "er-verify-abc123"
            )

        assert result is False

    @pytest.mark.asyncio
    @pytest.mark.parametrize("body", [{"Status": 3}, {"Status": 3, "Answer": None}])
    async def test_no_answer_section_returns_false(self, body):
        async def handler(request):
            return httpx.Response(200, json=body)  # NXDOMAIN

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            result = await verify_dns_txt_token(
                client, "concert.ee", "er-verify-abc123"
            )

        assert result is False

    @pytest.mark.asyncio
    @pytest.mark.parametrize("answer", ["x", ["x"], {}, ""])
    async def test_a_malformed_answer_is_unreadable(self, answer):
        transport = httpx.MockTransport(lambda r: json_response({"Answer": answer}))
        async with httpx.AsyncClient(transport=transport) as client:
            with pytest.raises(UnreadableBodyError):
                await verify_dns_txt_token(client, "concert.ee", "tok")


class TestClaimDnsRecordName:
    @pytest.mark.parametrize("mechanism", sorted(CLAIM_DNS_VERIFICATION_MECHANISMS))
    def test_dns_mechanism_names_the_label_under_the_domain(self, mechanism):
        assert (
            claim_dns_record_name(mechanism, "example.com")
            == f"{CLAIM_DNS_TXT_RECORD_LABEL}.example.com"
        )

    def test_non_dns_mechanism_has_no_record_name(self):
        assert claim_dns_record_name("email", "example.com") is None
        assert claim_dns_record_name(None, "example.com") is None

    def test_missing_domain_has_no_record_name(self):
        mechanism = sorted(CLAIM_DNS_VERIFICATION_MECHANISMS)[0]
        assert claim_dns_record_name(mechanism, None) is None
        assert claim_dns_record_name(mechanism, "") is None
