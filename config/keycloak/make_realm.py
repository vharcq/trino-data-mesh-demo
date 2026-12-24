#!/usr/bin/env python3
"""Write the Keycloak realm to build/realm/mesh.json, with one account per user of governance/policies.yml.

Four clients, and tokens that are good for one service only:
  mcp-host   what the person uses (Claude), only through the login page; its tokens are only good for the MCP server
  mcp-trino  the MCP server; it may exchange such a token for one that is only good for Trino
  trino      the web interface of Trino, through the login page
  trino-cli  direct access to Trino, for dbt and for verify.py
"""
import json
import os

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
with open(os.path.join(ROOT, "governance", "policies.yml"), encoding="utf-8") as f:
    users = list(yaml.safe_load(f)["users"])


def client(name, audience=None, password_login=False, secret=None, **more):
    result = {"clientId": name, "enabled": True, "protocol": "openid-connect", "standardFlowEnabled": False,
              "directAccessGrantsEnabled": password_login, "publicClient": secret is None, **more}
    if secret:
        result.update(clientAuthenticatorType="client-secret", secret=secret)
    if audience:
        result["protocolMappers"] = [{
            "name": f"audience-{audience}", "protocol": "openid-connect", "protocolMapper": "oidc-audience-mapper",
            "config": {"included.client.audience": audience, "access.token.claim": "true", "id.token.claim": "false"}}]
    return result


def account(name, password):
    return {"username": name, "enabled": True, "emailVerified": True, "firstName": name, "lastName": "Demo",
            "email": f"{name}@example.com", "credentials": [{"type": "password", "value": password, "temporary": False}]}


secret = os.environ["MCP_CLIENT_SECRET"]
realm = {
    "realm": "mesh", "enabled": True, "sslRequired": "none", "accessTokenLifespan": 900,
    "clients": [client("mcp-host", "mcp-trino", standardFlowEnabled=True, redirectUris=["http://localhost:8765/callback"],
                       attributes={"pkce.code.challenge.method": "S256"}),
                client("mcp-trino", "trino", secret=secret, attributes={"standard.token.exchange.enabled": "true"}),
                client("trino", "trino", secret=os.environ["TRINO_UI_CLIENT_SECRET"], standardFlowEnabled=True,
                       redirectUris=["https://localhost:8443/oauth2/callback"],
                       attributes={"post.logout.redirect.uris": "https://localhost:8443/ui/logout/logout.html"}),
                client("trino-cli", "trino", password_login=True)],
    "users": [account(u, os.environ["USERS_PASSWORD"]) for u in users] + [account("dbt", os.environ["DBT_PASSWORD"])],
}
os.makedirs(os.path.join(ROOT, "build", "realm"), exist_ok=True)
with open(os.path.join(ROOT, "build", "realm", "mesh.json"), "w", encoding="utf-8") as f:
    json.dump(realm, f, indent=1)
