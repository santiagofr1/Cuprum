"""The session token of the servers the tests start (conftest.py puts it in CUPRUM_TOKEN)."""
TOKEN = "cuprum-test-session-token"
AUTH = {"Authorization": f"token {TOKEN}"}


def login(base):
    """The address a browser opens first: it leaves the cookie and redirects to `base`."""
    return f"{base}/?token={TOKEN}"
