#!/usr/bin/env python3
"""Who sees what: every account logs in to Trino with its own token, and every answer is compared
with the expected one. Then the ways around the rules are tried. Exit code 1 if anything differs."""
import json
import os
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import trino

import fake_browser
import login

CA = os.environ["MESH_CA"]
TOKEN_URL = "https://localhost:8444/realms/mesh/protocol/openid-connect/token"
CTX = ssl.create_default_context(cafile=CA)


def token(user):
    password = os.environ["DBT_PASSWORD" if user == "dbt" else "USERS_PASSWORD"]
    data = urllib.parse.urlencode({"grant_type": "password", "client_id": "trino-cli",
                                   "username": user, "password": password}).encode()
    with urllib.request.urlopen(TOKEN_URL, data, context=CTX, timeout=20) as answer:
        return json.load(answer)["access_token"]


TOKENS = {}


def query(user, sql, as_user=None, bearer=None):
    """Rows as text, or the error of Trino as a string."""
    connection = trino.dbapi.connect(
        host="localhost", port=8443, http_scheme="https", verify=CA, catalog="lake", user=as_user or user,
        auth=trino.auth.JWTAuthentication(bearer or TOKENS[user]), request_timeout=30, max_attempts=1)
    try:
        cursor = connection.cursor()
        cursor.execute(sql)
        return [tuple(None if v is None else str(v) for v in row) for row in cursor.fetchall()]
    except Exception as error:                       # noqa: BLE001 - the refusal is the result
        return f"{type(error).__name__}: {getattr(error, 'message', error)}"


def mcp(bearer):
    """The HTTP status of the MCP server for the first message of a session."""
    message = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "verify", "version": "1"}}}
    return status(urllib.request.Request("https://localhost:8440/mcp", json.dumps(message).encode(), {
        "Content-Type": "application/json", "Accept": "application/json, text/event-stream",
        "Authorization": f"Bearer {bearer}"}))


def status(request):
    try:
        with urllib.request.urlopen(request, context=CTX, timeout=20) as answer:
            return answer.status
    except urllib.error.HTTPError as error:
        return error.code


def login_checks():
    """The person logs in on the page of Keycloak: that is the only way to a token for the MCP server."""
    password = os.environ["USERS_PASSWORD"]
    tokens = login.login(fake_browser.person("rep_alice", password))
    yield "login: page of Keycloak", login.username(tokens), "rep_alice"
    yield "login: accepted by the MCP", mcp(tokens["access_token"]), 200
    yield "login: token for Trino at the MCP", mcp(TOKENS["rep_alice"]), 401
    result = query("rep_alice", INVOICES, bearer=tokens["access_token"])
    yield "login: token for the MCP at Trino", "401" in str(result), True
    login.logout(tokens)
    try:
        login.login(fake_browser.person("rep_alice", "wrong"), wait=4)
        yield "login: wrong password", "logged in", "no login"
    except SystemExit as error:
        yield "login: wrong password", str(error)[:8], "no login"
    form = {"grant_type": "password", "client_id": login.CLIENT, "username": "rep_alice", "password": password}
    yield "login: password without the page", status(urllib.request.Request(
        TOKEN_URL, urllib.parse.urlencode(form).encode())), 400
    ask = {"response_type": "code", "client_id": login.CLIENT, "scope": "openid", "code_challenge": "x" * 43,
           "code_challenge_method": "S256", "redirect_uri": "http://evil.example/callback"}
    yield "login: code sent to another site", status(f"{login.OIDC}/auth?" + urllib.parse.urlencode(ask)), 400


def web_checks():
    """The web interface of Trino: same login page, and nobody sees the queries of somebody else."""
    ui, secret = "https://localhost:8443/ui/", os.environ["USERS_PASSWORD"]
    yield "web: no login, no data", status(ui + "api/query"), 401
    browser, page = fake_browser.sign_in(ui, "rep_alice", secret)
    yield "web: page of Keycloak", page.url.startswith(ui), True
    seen = {q["sessionUser"] for q in json.load(browser.open(ui + "api/query", timeout=20))}
    yield "web: only own queries", sorted(seen), ["rep_alice"]
    other = query("dbt", "SELECT max(query_id) FROM system.runtime.queries WHERE \"user\" = 'dbt'")[0][0]
    try:
        yield "web: query of somebody else", browser.open(ui + "api/query/" + other, timeout=20).status, 403
    except urllib.error.HTTPError as error:
        yield "web: query of somebody else", error.code, 403
    _, page = fake_browser.sign_in(ui, "rep_alice", "wrong")
    yield "web: wrong password", page.url.startswith("https://localhost:8444/"), True


def nginx_checks():
    """The page with the links is public, the files next to it are not."""
    site = "https://localhost:8440/"
    yield "nginx: page with the links", status(site), 200
    yield "nginx: file of the passwords", status(site + "build/secrets.env"), 404
    yield "nginx: file, other spelling", status(site + "%2e%2e/build/secrets.env"), 400


DENIED = "denied"        # expected: an access error
COST = "SELECT label_name, track_id, cost_price FROM chinook_music.iv_catalog ORDER BY track_id"
SALES_COST = "SELECT label_name, cost_price FROM chinook_analytics.iv_sales ORDER BY invoice_id, track_title DESC"
MARGIN = "SELECT label_name, revenue, margin FROM chinook_analytics.agg_sales_by_label ORDER BY label_name"
INVOICES = "SELECT invoice_id, email FROM chinook_sales.iv_invoices ORDER BY invoice_id"
LINES = "SELECT line_id FROM chinook_sales.iv_invoice_line ORDER BY line_id"
ENTITY = "SELECT customer_id, email FROM chinook_sales.be_customer ORDER BY customer_id"

ALL = {1: "0.70", 2: "0.65", 3: "0.60", 4: "0.55", 5: "0.50", 6: "0.48", 7: "0.52"}
LABEL = {1: "Blue Note", 2: "Blue Note", 3: "Blue Note", 4: "Blue Note", 5: "Motown", 6: "Motown", 7: "Verve"}


def cost(*labels):
    return [(LABEL[t], str(t), c if LABEL[t] in labels else None) for t, c in ALL.items()]


def margin(*labels):
    rows = [("Blue Note", "3.87", "1.87"), ("Motown", "1.29", "0.79"), ("Verve", "2.97", "1.41")]
    return [(name, revenue, m if name in labels else None) for name, revenue, m in rows]


def mail(clear, *ids):
    names = {1: "alice", 2: "bob", 3: "chloe"}
    return [(str(i), f"{names[i]}@example.com" if clear else None) for i in ids]


EVERY = ("Blue Note", "Motown", "Verve")
CHECKS = [  # rule, account, query, expected
    ("cost", "dbt", COST, cost(*EVERY)),
    ("cost", "buyer_blue", COST, cost("Blue Note")),
    ("cost", "buyer_red", COST, cost("Motown")),
    ("cost", "analyst_bob", COST, cost()),
    ("cost", "rep_alice", COST, cost()),
    ("cost across products", "buyer_blue", SALES_COST,
     [("Blue Note", "0.70"), ("Blue Note", "0.60"), ("Motown", None), ("Verve", None)]),
    ("margin", "dbt", MARGIN, margin(*EVERY)),
    ("margin", "buyer_blue", MARGIN, margin("Blue Note")),
    ("margin", "analyst_bob", MARGIN, margin()),
    ("margin", "support_sarah", MARGIN, margin()),
    ("own customers", "rep_alice", INVOICES, mail(False, 1, 2)),
    ("own customers", "rep_ben", INVOICES, mail(False, 3)),
    ("own customers", "rep_alice", LINES, [("1",), ("2",), ("3",)]),
    ("own customers", "rep_alice", ENTITY, mail(False, 1, 2)),
    ("own customers", "rep_alice", "SELECT DISTINCT customer_id FROM chinook_analytics.iv_sales ORDER BY 1", [("1",), ("2",)]),
    ("personal data", "analyst_bob", INVOICES, mail(False, 1, 2, 3)),
    ("personal data", "support_sarah", INVOICES, mail(True, 1, 2, 3)),
    ("personal data", "support_sarah", ENTITY, mail(True, 1, 2, 3)),
    ("deny", "analyst_bob", SALES_COST, DENIED),
    ("deny", "rep_alice", MARGIN, DENIED),
    ("deny", "buyer_blue", INVOICES, DENIED),
    ("two roles", "lead_dana", INVOICES, mail(True, 1, 2, 3)),
    ("two roles", "lead_dana", SALES_COST, DENIED),
    ("raw data", "buyer_blue", "SELECT * FROM source.music.track", DENIED),
    ("raw data", "buyer_blue", "SELECT * FROM source.security.buyer_label", DENIED),
    # ways around the rules
    ("bypass: guess the cost", "buyer_blue", "SELECT count(*) FROM chinook_music.iv_catalog WHERE cost_price = 0.50", [("0",)]),
    ("bypass: aggregate", "analyst_bob", "SELECT max(cost_price), sum(margin) FROM chinook_music.iv_catalog, chinook_analytics.agg_sales_by_label", [(None, None)]),
    ("bypass: statistics", "analyst_bob", "SHOW STATS FOR chinook_analytics.agg_sales_by_label", "no cost"),
    ("bypass: statistics", "analyst_bob", "SHOW STATS FOR (SELECT * FROM chinook_analytics.agg_sales_by_label)", "no cost"),
    ("bypass: statistics", "analyst_bob", "SHOW STATS FOR (SELECT margin FROM chinook_analytics.agg_sales_by_label WHERE margin > 0)", "no cost"),
    ("bypass: file statistics", "analyst_bob", 'SELECT * FROM chinook_analytics."agg_sales_by_label$files"', DENIED),
    ("bypass: past version", "analyst_bob", "SELECT margin FROM chinook_analytics.agg_sales_by_label FOR TIMESTAMP AS OF current_timestamp - INTERVAL '1' SECOND", [(None,)] * 3),
    ("bypass: own copy", "analyst_bob", "CREATE TABLE chinook_analytics.copy AS SELECT 1 AS x", DENIED),
    ("bypass: other people's queries", "analyst_bob", "SELECT query FROM system.runtime.queries", DENIED),
]


def ok(result, expected):
    if expected == DENIED:
        return isinstance(result, str) and "Access Denied" in result
    if expected == "no cost":          # columns 5 and 6 of SHOW STATS: lowest and highest value
        found = [row for row in result if row[0] == "margin"] if isinstance(result, list) else []
        return len(found) == 1 and found[0][5:] == (None, None)
    return result == expected


def main():
    users = sorted({c[1] for c in CHECKS})
    with ThreadPoolExecutor(8) as pool:
        TOKENS["dbt"] = token("dbt")
        TOKENS.update(zip(users, pool.map(token, users)))
        results = list(pool.map(lambda c: query(c[1], c[2]), CHECKS))
    failed = 0
    rows = [(rule, user, ok(result, expected), result, expected)
            for (rule, user, _, expected), result in zip(CHECKS, results)]
    # identity: a token cannot be used for somebody else, nor for another service
    result = query("rep_alice", INVOICES, as_user="support_sarah")
    rows.append(("bypass: claim to be support_sarah", "rep_alice", ok(result, DENIED), result, DENIED))
    rows += [(rule, "rep_alice", result == expected, str(result), expected)
             for checks in (login_checks, web_checks, nginx_checks) for rule, result, expected in checks()]
    for rule, user, good, result, expected in rows:
        failed += not good
        text = result if isinstance(result, str) else ", ".join("/".join("NULL" if v is None else v for v in r) for r in result)
        print(f"{'ok  ' if good else 'FAIL'} {rule:34} {user:14} {text if len(text) < 230 else '...' + text[-230:]}")
        if not good:
            print(f"     expected: {expected}")
    print(f"\n{len(rows) - failed} of {len(rows)} checks passed")
    sys.exit(bool(failed))


if __name__ == "__main__":
    main()
