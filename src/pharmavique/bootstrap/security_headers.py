"""Browser protection headers on every answer: the API's and the website's it serves.

The website keeps the sign-in refresh token in the browser, so another site must not be able to show
it inside a frame and trick a click (on "delete my account", for example), and a browser must never
guess a file's type from its content. A header a route already set is left as it is.

A full Content-Security-Policy for the scripts is not set here: the Expo export's inline code was
never measured against one, and a wrong policy is a blank screen. Only `frame-ancestors` is.
"""

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "frame-ancestors 'none'",
    "Referrer-Policy": "strict-origin-when-cross-origin",
}


class SecurityHeadersMiddleware:
    """A plain ASGI middleware, so streamed answers (the assistant's heartbeat) pass untouched."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        async def with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in HEADERS.items():
                    if name not in headers:
                        headers[name] = value
            await send(message)

        await self._app(scope, receive, with_headers)
