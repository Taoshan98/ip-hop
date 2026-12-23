"""
Security regression tests for authentication, rate limiting, IP validation, and provider IDs.
"""
from datetime import timedelta
from unittest.mock import AsyncMock, Mock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.v1.endpoints.auth import reset_login_rate_limits
from app.core import security
from app.core.exceptions import ProviderError
from app.core.ip_fetcher import IPFetcher
from app.providers.cloudflare import CloudflareProvider
from app.providers.duckdns import DuckDNSProvider
from app.providers.dynu import DynuProvider
from app.schemas.providers import DomainConfig
from app.services.ddns_service import _sanitize_error_message


@pytest.fixture(autouse=True)
def _reset_rate_limit():
    reset_login_rate_limits()
    yield
    reset_login_rate_limits()


class TestAuthEnforcement:
    """Verify forged and expired tokens are rejected across all protected routes."""

    @pytest.mark.parametrize(
        "method,path,kwargs",
        [
            ("get", "/api/v1/providers", {}),
            (
                "post",
                "/api/v1/providers",
                {
                    "json": {
                        "name": "Evil",
                        "type": "cloudflare",
                        "credentials": {"token": "x"},
                        "is_enabled": True,
                    }
                },
            ),
            ("get", "/api/v1/domains", {}),
            ("post", "/api/v1/domains/1/update_ip", {}),
            ("get", "/api/v1/metrics/dashboard", {}),
        ],
    )
    def test_forged_bearer_token_rejected(self, client: TestClient, method, path, kwargs):
        response = getattr(client, method)(
            path, headers={"Authorization": "Bearer fake_token"}, **kwargs
        )
        assert response.status_code == 401

    @pytest.mark.parametrize(
        "method,path",
        [
            ("get", "/api/v1/providers"),
            ("get", "/api/v1/domains"),
            ("get", "/api/v1/metrics/dashboard"),
        ],
    )
    def test_forged_cookie_rejected(self, client: TestClient, method, path):
        client.cookies.set("access_token", "fake_cookie_token")
        response = getattr(client, method)(path)
        assert response.status_code == 401

    def test_expired_jwt_rejected(self, client: TestClient, admin_user: dict):
        expired = security.create_access_token(
            subject=admin_user["username"], expires_delta=timedelta(seconds=-5)
        )
        response = client.get(
            "/api/v1/providers", headers={"Authorization": f"Bearer {expired}"}
        )
        assert response.status_code == 401

    def test_login_rate_limit(self, client: TestClient, admin_user: dict):
        for _ in range(10):
            r = client.post(
                "/api/v1/auth/token",
                data={"username": admin_user["username"], "password": "WrongPassword123!"},
            )
            assert r.status_code == 401
        r = client.post(
            "/api/v1/auth/token",
            data={"username": admin_user["username"], "password": admin_user["password"]},
        )
        assert r.status_code == 429

    def test_docs_disabled_by_default(self, client: TestClient):
        assert client.get("/docs").status_code == 404
        assert client.get("/openapi.json").status_code == 404


class TestInputValidationAndRedaction:
    """Verify IP validation, ID traversal blocking, and secret redaction."""

    @pytest.mark.parametrize(
        "ip,expected",
        [
            ("1.1.1.1", True),
            ("5.91.220.186", True),
            ("999.999.999.999", False),
            ("127.0.0.1", False),
            ("192.168.1.1", False),
            ("10.0.0.1", False),
            ("172.16.0.1", False),
            ("not-an-ip", False),
        ],
    )
    def test_ip_fetcher_validation(self, ip, expected):
        fetcher = IPFetcher()
        assert fetcher._validate_ip(ip) is expected

    @pytest.mark.asyncio
    async def test_cloudflare_rejects_traversal_ids(self):
        provider = CloudflareProvider(auth_token="test_token")
        cfg_bad_zone = DomainConfig(name="example.com", zone_id="../evil", record_id="abc123")
        cfg_bad_rec = DomainConfig(name="example.com", zone_id="abc123", record_id="123/../../x")
        assert await provider.update_record("1.1.1.1", cfg_bad_zone) is False
        assert await provider.update_record("1.1.1.1", cfg_bad_rec) is False

    @pytest.mark.asyncio
    async def test_dynu_rejects_traversal_id(self):
        provider = DynuProvider(auth_token="test_token")
        cfg_bad = DomainConfig(name="example.com", id="../evil")
        assert await provider.update_record("1.1.1.1", cfg_bad) is False

    @pytest.mark.asyncio
    async def test_duckdns_error_does_not_leak_token(self):
        secret = "super-secret-duckdns-token"
        with patch("httpx.AsyncClient") as mock_client_cls:
            mock_client = mock_client_cls.return_value.__aenter__.return_value
            mock_client.get = AsyncMock(
                side_effect=httpx.ConnectError(f"Failed URL https://www.duckdns.org/update?token={secret}")
            )
            provider = DuckDNSProvider(token=secret)
            with pytest.raises(ProviderError) as exc_info:
                await provider.update_record("1.1.1.1", DomainConfig(name="myhost"))
            assert secret not in str(exc_info.value)

    def test_sanitize_error_message_redacts_tokens(self):
        raw = "GET https://www.duckdns.org/update?domains=foo&token=abc123secret&ip=1.1.1.1 failed"
        sanitized = _sanitize_error_message(raw)
        assert "abc123secret" not in sanitized
        assert "token=[REDACTED]" in sanitized
