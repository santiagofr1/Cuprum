"""Who may talk to the server, checked before a request reaches a route (and before its body is read).

The server is on loopback, which other web pages open in the same browser and other users of the same computer can reach
too. So: `Host` must be this server (a rebound DNS name is refused), an `Origin` must be this server, everything but the
static files of the page (and /api/hello, which tells nothing of the project: instances.py) needs the session token (cookie or `Authorization: token <t>`), and a body must be JSON.
"""
import hmac
import json
import os
import re
import secrets
from urllib.parse import parse_qsl, urlencode

WRITES = ("POST", "PUT", "PATCH", "DELETE")
TOKEN_FORM = re.compile(r"[A-Za-z0-9._~-]{8,}")
NO_TOKEN = ("Not authorized: open the address that Cuprum printed when it started (it ends in ?token=...), "
            "or send the header 'Authorization: token <token>'")


def session_token(given=None):
    """`given`, else CUPRUM_TOKEN, else a new random one. Raises ValueError for one that cannot go in a URL and a cookie
    as it is, or is too short."""
    token = given or os.environ.get("CUPRUM_TOKEN")
    if not token:
        return secrets.token_urlsafe(32)
    if not TOKEN_FORM.fullmatch(token):
        raise ValueError("CUPRUM_TOKEN must be at least 8 characters of letters, digits and . _ ~ -")
    return token


def cookie_name(port):
    """Browsers share the cookies of a host between its ports: with the port in the name, two instances do not log each
    other out."""
    return f"cuprum_token_{port}"


class Guard:
    """ASGI middleware around the whole application: nothing is reached without passing it."""

    def __init__(self, app, token, port):
        self.app = app
        self.token = token.encode()
        self.cookie = cookie_name(port)
        self.hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        self.origins = {"http://" + h for h in self.hosts}

    def _matches(self, value):
        return hmac.compare_digest(value.encode("latin-1", "replace"), self.token)

    def _authorized(self, headers):
        for value in headers.get("authorization", []):
            scheme, _, given = value.partition(" ")
            if scheme.lower() == "token" and self._matches(given.strip()):
                return True
        for value in headers.get("cookie", []):
            for part in value.split(";"):
                name, _, given = part.strip().partition("=")
                if name == self.cookie and self._matches(given):
                    return True
        return False

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            if scope["type"] == "websocket":                # there is none, and none may open unchecked
                return await send({"type": "websocket.close"})
            return await self.app(scope, receive, send)
        headers = {}
        for name, value in scope["headers"]:
            headers.setdefault(name.decode("latin-1").lower(), []).append(value.decode("latin-1"))
        method, path = scope["method"], scope["path"]

        if [h.lower() for h in headers.get("host", [])] not in [[h] for h in self.hosts]:
            return await _refuse(send, 403, "Host not allowed")
        if any(o.lower() not in self.origins for o in headers.get("origin", [])):
            return await _refuse(send, 403, "Origin not allowed")

        if path == "/" and method in ("GET", "HEAD"):
            query = parse_qsl(scope["query_string"].decode("latin-1"), keep_blank_values=True)
            given = [v for k, v in query if k == "token"]
            if given:
                if not self._matches(given[0]):
                    return await _refuse(send, 401, NO_TOKEN)
                return await self._log_in(send, [(k, v) for k, v in query if k != "token"])
        public = method in ("GET", "HEAD") and (path in ("/", "/api/hello") or path.startswith("/static/"))
        if not public and not self._authorized(headers):
            return await _refuse(send, 401, NO_TOKEN)

        if method in WRITES:
            try:
                length = int(headers.get("content-length", ["0"])[0] or 0)
            except ValueError:
                length = -1
            if length < 0:
                return await _refuse(send, 400, "Invalid Content-Length")
            if length > 0 or "transfer-encoding" in headers:
                if headers.get("content-type", [""])[0].split(";")[0].strip().lower() != "application/json":
                    return await _refuse(send, 415, "Content-Type must be application/json")

        started = False

        async def reply(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                message = dict(message, headers=[*message.get("headers", []), (b"cache-control", b"no-store")])
            await send(message)
        # HEAD is answered as GET; the server below knows it was HEAD and sends no body
        inner = dict(scope, method="GET") if method == "HEAD" else scope
        try:
            await self.app(inner, receive, reply)
        except Exception as e:
            if started:
                raise
            await _answer(send, 500, str(e))

    async def _log_in(self, send, rest):
        """The token of the URL becomes a cookie that scripts cannot read and other sites do not send, and leaves the
        address bar and the history."""
        cookie = f"{self.cookie}={self.token.decode()}; Path=/; HttpOnly; SameSite=Strict"
        target = "/" + ("?" + urlencode(rest) if rest else "")
        await send({"type": "http.response.start", "status": 303, "headers": [
            (b"location", target.encode("latin-1")), (b"set-cookie", cookie.encode("latin-1")),
            (b"referrer-policy", b"no-referrer"), (b"cache-control", b"no-store"), (b"content-length", b"0")]})
        await send({"type": "http.response.body", "body": b""})


async def _answer(send, status, message, extra=()):
    body = json.dumps({"error": message}).encode()
    await send({"type": "http.response.start", "status": status, "headers": [
        (b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
        (b"cache-control", b"no-store"), *extra]})
    await send({"type": "http.response.body", "body": body})


async def _refuse(send, status, message):
    """Refuse a request before reading its body: the connection is closed so the unread body is not taken as a request."""
    await _answer(send, status, message, [(b"connection", b"close")])
