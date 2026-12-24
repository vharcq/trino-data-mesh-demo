#!/usr/bin/env python3
"""Keycloak imports the realm file only once. This brings a realm that exists up to date:
its clients, and no long-lived tokens."""
import json
import os
import ssl
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TRUST = ssl.create_default_context(cafile=os.environ["MESH_CA"])


def call(path, data=None, method=None, **headers):
    request = urllib.request.Request("https://localhost:8444/" + path, data, headers, method=method)
    with urllib.request.urlopen(request, context=TRUST, timeout=30) as answer:
        return json.loads(answer.read() or "null")


admin = call("realms/master/protocol/openid-connect/token", urllib.parse.urlencode({
    "grant_type": "password", "client_id": "admin-cli", "username": "admin",
    "password": os.environ["KEYCLOAK_ADMIN_PASSWORD"]}).encode())["access_token"]
with open(os.path.join(ROOT, "build", "realm", "mesh.json"), encoding="utf-8") as f:
    clients = json.load(f)["clients"]
headers = {"Authorization": f"Bearer {admin}", "Content-Type": "application/json"}
call("admin/realms/mesh/partialImport",
     json.dumps({"ifResourceExists": "OVERWRITE", "clients": clients}).encode(), **headers)

# Claude asks for a long-lived token as soon as Keycloak offers it. It is not offered: the access to
# the data ends with the session of the person.
for scope in call("admin/realms/mesh/client-scopes", **headers):
    if scope["name"] == "offline_access":
        call(f"admin/realms/mesh/client-scopes/{scope['id']}", method="DELETE", **headers)
