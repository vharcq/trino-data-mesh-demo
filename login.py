"""Log in on the page of Keycloak and come back with a token (authorization code + PKCE).
This program never sees the password: the browser gives it to Keycloak only."""
import base64
import hashlib
import http.server
import json
import os
import secrets
import ssl
import time
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
OIDC = "https://localhost:8444/realms/mesh/protocol/openid-connect"
CLIENT, PORT = "mcp-host", 8765          # as in config/keycloak/make_realm.py and .mcp.json
REDIRECT = f"http://localhost:{PORT}/callback"
TRUST = ssl.create_default_context(cafile=os.path.join(ROOT, "build", "certs", "ca.crt"))


def post(endpoint, **fields):
    with urllib.request.urlopen(f"{OIDC}/{endpoint}", urllib.parse.urlencode(fields).encode(),
                                context=TRUST, timeout=20) as answer:
        return json.loads(answer.read() or "{}")


def username(tokens):
    """Only to display it: the MCP server is the one that verifies the token."""
    body = tokens["access_token"].split(".")[1]
    return json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))["preferred_username"]


def login(open_page, hint="", wait=180):
    """open_page(url) shows the login page, or fills it in (verify.py)."""
    verifier, state = secrets.token_urlsafe(48), secrets.token_urlsafe(16)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    answer = {}

    class Callback(http.server.BaseHTTPRequestHandler):
        timeout = 5      # a browser may open a connection and send nothing

        def do_GET(self):
            url = urllib.parse.urlsplit(self.path)
            got = dict(urllib.parse.parse_qsl(url.query))
            mine = url.path == "/callback" and got.get("state") == state
            if mine:
                answer.update(got)
            self.send_response(200 if mine else 404)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"Logged in, you can close this page." if "code" in answer else b"No login.")

        def log_message(self, *_):
            pass

    with http.server.ThreadingHTTPServer(("127.0.0.1", PORT), Callback) as server:
        server.daemon_threads, server.timeout = True, 1
        open_page(f"{OIDC}/auth?" + urllib.parse.urlencode({
            "response_type": "code", "client_id": CLIENT, "redirect_uri": REDIRECT, "scope": "openid", "state": state,
            "code_challenge": challenge, "code_challenge_method": "S256", "login_hint": hint}))
        end = time.monotonic() + wait
        while not answer and time.monotonic() < end:
            server.handle_request()
    if "code" not in answer:
        raise SystemExit(f"no login: {answer.get('error_description') or answer.get('error') or 'nobody logged in'}")
    return post("token", grant_type="authorization_code", client_id=CLIENT, code=answer["code"],
                redirect_uri=REDIRECT, code_verifier=verifier)


def logout(tokens):
    post("logout", client_id=CLIENT, refresh_token=tokens["refresh_token"])
