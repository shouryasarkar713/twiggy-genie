"""A public Host allow-list must not lock Genie out of its own loopback MCP endpoint."""
from app.mcp_server import build_mcp


def test_host_allow_list_keeps_loopback(monkeypatch):
    monkeypatch.setenv("MCP_ALLOWED_HOSTS", "twiggy.example.com")
    security = build_mcp().settings.transport_security
    assert security.enable_dns_rebinding_protection
    assert {"twiggy.example.com", "127.0.0.1:*", "localhost:*"} <= set(security.allowed_hosts)
    assert "evil.example.net" not in security.allowed_hosts
