"""Access control for the HTTP transport."""

from __future__ import annotations

import ipaddress
import secrets

from fastmcp.server.auth import AccessToken, TokenVerifier

TOKEN_ENV = "GROCY_MCP_TOKEN"
MIN_TOKEN_LENGTH = 16


class SharedTokenVerifier(TokenVerifier):
    """Accepts one shared secret, sent as ``Authorization: Bearer <token>``."""

    def __init__(self, token: str) -> None:
        super().__init__()
        self._token = token.encode()

    async def verify_token(self, token: str) -> AccessToken | None:
        if not secrets.compare_digest(token.encode(), self._token):
            return None
        return AccessToken(token=token, client_id="grocy-mcp", scopes=[])


def is_loopback(host: str) -> bool:
    """True when only this machine can reach a server bound to ``host``."""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False
