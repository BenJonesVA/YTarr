"""Response headers that limit what a browser lets YTarr's pages do, and who can frame them."""

from __future__ import annotations

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

# The Google Cast SDK, see frontend/src/cast.ts. Without a scheme it means HTTPS on an HTTPS page;
# on http://localhost the SDK loads the rest of itself over HTTP.
CAST = "www.gstatic.com"
SWAGGER = "https://cdn.jsdelivr.net"  # FastAPI's docs page loads Swagger UI from here


def _policy(scripts: str, styles: str) -> str:
    return "; ".join(
        (
            "default-src 'self'",
            f"script-src 'self' {scripts}",
            # Mantine writes <style> tags and style attributes.
            f"style-src 'self' 'unsafe-inline' {styles}".rstrip(),
            # Thumbnails and avatars come from several YouTube and Plex hosts.
            "img-src 'self' data: https:",
            f"connect-src 'self' {CAST}",
            "object-src 'none'",
            "base-uri 'none'",
            "form-action 'self'",
            "frame-ancestors 'self'",
        )
    )


APP_POLICY = _policy(CAST, "")
DOCS_POLICY = _policy(f"'unsafe-inline' {SWAGGER}", SWAGGER)

HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "SAMEORIGIN",  # frame-ancestors, for old browsers
    "Referrer-Policy": "same-origin",
}


class SecurityHeaders:
    """Plain ASGI, so video ranges and the event stream pass through unbuffered.

    No Strict-Transport-Security: YTarr itself speaks HTTP, and only the proxy in front of it
    knows whether HTTPS is there to stay.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        policy = DOCS_POLICY if scope["path"] == "/api/docs" else APP_POLICY

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Content-Security-Policy"] = policy
                for name, value in HEADERS.items():
                    headers[name] = value
            await send(message)

        await self.app(scope, receive, send_with_headers)
