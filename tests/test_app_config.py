"""Verify application service configuration."""

from __future__ import annotations

from pathlib import Path

import yaml

from grocery_tracker.receipts import receipt_ai


def test_grocery_compose_limits_published_services() -> None:
    """Publish loopback by default and replace that port for OIDC."""
    root = Path(__file__).resolve().parents[1]
    config = yaml.safe_load((root / "compose.yml").read_text())
    auth = yaml.load((root / "compose.auth.yml").read_text(), Loader=yaml.BaseLoader)
    services = config["services"]
    grocery = services["grocery"]
    assert grocery["ports"] == ["127.0.0.1:${GROCERY_LOCAL_PORT:-8765}:8765"]
    assert grocery["environment"]["GROCERY_LOCAL_MODE"] == "1"
    assert "GROCERY_AUTH_PROXY" not in grocery["environment"]
    assert "oauth2-proxy" not in services
    secured_grocery = auth["services"]["grocery"]
    assert secured_grocery["ports"] == []
    assert secured_grocery["networks"] == ["backend"]
    assert secured_grocery["environment"]["GROCERY_LOCAL_MODE"] == "0"
    assert secured_grocery["environment"]["GROCERY_AUTH_PROXY"] == "oauth2-proxy"
    assert config["networks"]["backend"]["internal"] is True
    proxy = auth["services"]["oauth2-proxy"]
    assert proxy["build"] == {"context": ".", "dockerfile": "Dockerfile.proxy"}
    probe = proxy["healthcheck"]["test"]
    assert probe[:3] == ["CMD", "/usr/local/bin/busybox", "wget"]
    proxy_dockerfile = Path(__file__).resolve().parents[1] / "Dockerfile.proxy"
    assert f"COPY --from=probe /bin/busybox {probe[1]}" in proxy_dockerfile.read_text()
    for service in (grocery, services["ocr-worker"], proxy):
        build = service["build"]
        assert build["context"] == "."
        assert (Path(__file__).resolve().parents[1] / build["dockerfile"]).is_file()
    assert proxy["ports"] == [
        "${GROCERY_BIND_IP:?Set the proxy listener address}:${GROCERY_PORT:-8877}:4180"
    ]
    assert proxy["environment"]["OAUTH2_PROXY_PROVIDER"] == "oidc"
    assert proxy["environment"]["OAUTH2_PROXY_REDIRECT_URL"] == (
        "${GROCERY_OIDC_REDIRECT_URL:?Set the HTTPS OIDC callback URL}"
    )
    assert proxy["environment"]["OAUTH2_PROXY_EMAIL_DOMAINS"] == (
        "${GROCERY_OIDC_EMAIL_DOMAINS:-*}"
    )
    assert proxy["environment"]["OAUTH2_PROXY_CODE_CHALLENGE_METHOD"] == "S256"
    assert proxy["environment"]["OAUTH2_PROXY_COOKIE_SECURE"] == "true"
    assert proxy["environment"]["OAUTH2_PROXY_UPSTREAMS"] == ("http://grocery:8765/")
    timeout = proxy["environment"]["OAUTH2_PROXY_UPSTREAM_TIMEOUT"]
    assert timeout.endswith("s")
    assert int(timeout[:-1]) > receipt_ai.PROVIDER_TIMEOUT_SECONDS
    for name in ("ocr-worker", "temporal", "temporal-db"):
        assert "ports" not in services[name]
        assert services[name]["networks"] == ["backend"]
    assert services["grocery"]["environment"]["GROCERY_TEMPORAL_ADDRESS"] == (
        "temporal:7233"
    )
    assert services["ocr-worker"]["volumes"] == ["grocery_data:/data"]
    assert services["temporal-db"]["volumes"] == [
        "temporal_data:/var/lib/postgresql/data"
    ]
