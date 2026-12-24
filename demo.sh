#!/usr/bin/env bash
# ./demo.sh start    PostgreSQL, Keycloak, Trino and the MCP server (this machine only)
# ./demo.sh build    dbt build, then the access rules generated from the tags
# ./demo.sh verify   who sees what, checked account by account
# ./demo.sh stop     stop what `start` started
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
export MESH_HOME="${MESH_HOME:-$HOME/trino-mesh}" MESH_BUILD="$ROOT/build"
export JAVA_HOME="$MESH_HOME/jdk" MESH_CA="$MESH_BUILD/certs/ca.crt"
PY="$MESH_HOME/venv-dbt/bin/python"; RUN="$MESH_HOME/run"; LOG="$MESH_HOME/log"
ISSUER=https://localhost:8444/realms/mesh
mkdir -p "$MESH_BUILD/certs" "$RUN" "$LOG" "$MESH_HOME/data/lake" "$MESH_HOME/data/trino"

secrets() {
  local f="$MESH_BUILD/secrets.env"
  touch "$f"; for v in TRINO_SHARED_SECRET MCP_CLIENT_SECRET TRINO_UI_CLIENT_SECRET KEYCLOAK_ADMIN_PASSWORD USERS_PASSWORD DBT_PASSWORD PG_PASSWORD; do
    grep -q "^$v=" "$f" || echo "$v=$(openssl rand -hex 24)" >> "$f"; done
  set -a; . "$f"; set +a
}

certs() {
  [ -s "$MESH_CA" ] && return
  if command -v mkcert.exe > /dev/null; then   # certificates that this PC trusts: no warning in the browser
    ( cd "$MESH_BUILD/certs"
      mkcert.exe -cert-file keycloak.crt -key-file keycloak.key localhost 127.0.0.1
      cat keycloak.key keycloak.crt > trino.pem
      cp "$(wslpath "$(mkcert.exe -CAROOT | tr -d '\r')")/rootCA.pem" ca.crt ) > "$LOG/certs.log" 2>&1
    return
  fi
  local tmp; tmp=$(mktemp -d)       # the key of the authority stays here, and is never copied
  ( cd "$tmp"
    openssl req -x509 -newkey rsa:2048 -nodes -days 365 -subj "/CN=trino-data-mesh-demo CA" -keyout ca.key -out ca.crt \
      -addext "basicConstraints=critical,CA:TRUE" -addext "keyUsage=critical,keyCertSign,cRLSign"
    printf 'basicConstraints=critical,CA:FALSE\nextendedKeyUsage=serverAuth\nsubjectAltName=DNS:localhost,IP:127.0.0.1\n' > ext
    for n in trino keycloak; do
      openssl req -newkey rsa:2048 -nodes -subj "/CN=$n" -keyout $n.key -out $n.csr
      openssl x509 -req -in $n.csr -CA ca.crt -CAkey ca.key -CAcreateserial -days 365 -extfile ext -out $n.crt
    done
    shred -u ca.key
    cat trino.key trino.crt > "$MESH_BUILD/certs/trino.pem"
    cp keycloak.key keycloak.crt ca.crt "$MESH_BUILD/certs/" ) 2> "$LOG/certs.log"
}

running() { [ -s "$RUN/$1.pid" ] && kill -0 "$(cat "$RUN/$1.pid")" 2>/dev/null; }

launch() {   # name, command...
  local name=$1; shift
  if running "$name"; then echo "$name: already running"; return; fi
  setsid nohup "$@" > "$LOG/$name.log" 2>&1 < /dev/null &
  echo $! > "$RUN/$name.pid"
}

wait_for() { # name, url
  for _ in $(seq 90); do
    if curl -sf --cacert "$MESH_CA" "$2" > "$RUN/answer" 2>/dev/null && ! grep -q '"starting":true' "$RUN/answer"; then
      echo "$1: ready"; return; fi
    running "$1" || break
    sleep 1
  done
  echo "$1 did not start, see $LOG/$1.log" >&2; tail -25 "$LOG/$1.log" >&2; exit 1
}

postgres() { # the raw data (database `source`) and the catalog of Iceberg (database `iceberg`)
  local bin="$MESH_HOME/postgres/usr/lib/postgresql/16/bin" data="$MESH_HOME/data/postgres"
  export LD_LIBRARY_PATH="$MESH_HOME/postgres/usr/lib/x86_64-linux-gnu" PGHOST=127.0.0.1 PGPORT=5433 PGUSER=mesh PGPASSWORD="$PG_PASSWORD"
  if [ ! -s "$data/PG_VERSION" ]; then
    "$bin/initdb" -D "$data" -U mesh --pwfile=<(echo "$PG_PASSWORD") -A scram-sha-256 -E UTF8 --locale=C.UTF-8 > "$LOG/initdb.log"
  fi
  launch postgres "$bin/postgres" -D "$data" -p 5433 -c listen_addresses=127.0.0.1 -c unix_socket_directories=
  for _ in $(seq 30); do "$bin/pg_isready" -q && break; sleep 1; done
  for db in source iceberg; do
    [ "$("$bin/psql" -d postgres -Atc "SELECT 1 FROM pg_database WHERE datname='$db'")" = 1 ] || "$bin/createdb" "$db"
  done
  ( cd "$ROOT/data" && PGOPTIONS="-c client_min_messages=warning" "$bin/psql" -d source -q -v ON_ERROR_STOP=1 -f "$ROOT/config/postgres/load.sql" )
  PGOPTIONS="-c client_min_messages=warning" "$bin/psql" -d iceberg -q -v ON_ERROR_STOP=1 -f "$ROOT/config/postgres/iceberg_catalog.sql"
  unset LD_LIBRARY_PATH
  echo "postgres: ready"
}

start() {
  postgres
  "$PY" "$ROOT/config/keycloak/make_realm.py"
  mkdir -p "$MESH_HOME/keycloak/data/import"; cp "$MESH_BUILD/realm/mesh.json" "$MESH_HOME/keycloak/data/import/"
  # before the first build: only dbt gets in
  [ -s "$MESH_BUILD/rules.json" ] || echo '{"catalogs":[{"user":"dbt","allow":"all"}],"schemas":[{"user":"dbt","owner":true}],"tables":[{"user":"dbt","privileges":["SELECT","INSERT","DELETE","UPDATE","OWNERSHIP","GRANT_SELECT"]}]}' > "$MESH_BUILD/rules.json"
  [ -s "$MESH_BUILD/groups.txt" ] || echo 'none:nobody' > "$MESH_BUILD/groups.txt"
  [ -s "$MESH_BUILD/context.json" ] || echo '{"version":1,"catalogs":["lake"],"tables":[],"terms":{}}' > "$MESH_BUILD/context.json"

  # preferIPv4Stack: without it WSL does not forward the port to Windows
  KC_BOOTSTRAP_ADMIN_USERNAME=admin KC_BOOTSTRAP_ADMIN_PASSWORD="$KEYCLOAK_ADMIN_PASSWORD" \
  JAVA_OPTS_APPEND=-Djava.net.preferIPv4Stack=true \
  JAVA_OPTS_KC_HEAP="-Xms64m -Xmx512m" launch keycloak "$MESH_HOME/keycloak/bin/kc.sh" start-dev --import-realm \
    --http-host 127.0.0.1 --http-port 8081 --https-port 8444 --hostname https://localhost:8444 --hostname-backchannel-dynamic true \
    --https-certificate-file "$MESH_BUILD/certs/keycloak.crt" --https-certificate-key-file "$MESH_BUILD/certs/keycloak.key"
  wait_for keycloak "$ISSUER/protocol/openid-connect/certs"
  "$PY" "$ROOT/config/keycloak/update_clients.py"

  PATH="$JAVA_HOME/bin:$PATH" launch trino "$MESH_HOME/trino/bin/launcher" run --etc-dir "$ROOT/config/trino" --data-dir "$MESH_HOME/data/trino"
  wait_for trino https://localhost:8443/v1/info

  export MCP_TRANSPORT=streamable-http MCP_PORT=3000 MCP_HEALTH_PORT=3001 \
    TRINO_HOST=localhost TRINO_PORT=8443 TRINO_HTTP_SCHEME=https TRINO_VERIFY="$MESH_CA" SSL_CERT_FILE="$MESH_CA" TRINO_CATALOG=lake \
    MCP_JWKS_URL="$ISSUER/protocol/openid-connect/certs" MCP_OIDC_ISSUER="$ISSUER" MCP_OIDC_AUDIENCE=mcp-trino \
    MCP_EXTENSIONS=token-policy MCP_ALLOWED_CLIENTS=mcp-host MCP_REQUIRED_SCOPES=openid \
    MCP_JWT_USER_CLAIM=preferred_username MCP_ALLOWED_HOSTS=localhost:8440 MCP_RESOURCE_URL=https://localhost:8440/mcp \
    TRINO_TOKEN_EXCHANGE_URL="$ISSUER/protocol/openid-connect/token" TRINO_TOKEN_EXCHANGE_CLIENT_ID=mcp-trino \
    TRINO_TOKEN_EXCHANGE_CLIENT_SECRET="$MCP_CLIENT_SECRET" TRINO_TOKEN_EXCHANGE_AUDIENCE=trino TRINO_TOKEN_EXCHANGE_VERIFY="$MESH_CA" \
    MCP_CONTEXT_PROVIDERS=file MCP_CONTEXT_FILE="$MESH_BUILD/context.json" MCP_CONTEXT_FILE_PROPERTIES=ai_context \
    MCP_CONTEXT_CANARY=source.music.track MCP_CONTEXT_TTL_SECONDS=5
  launch mcp "$MESH_HOME/venv-mcp/bin/python" -m akko_mcp_trino
  wait_for mcp http://localhost:3001/ready

  # MCP_ALLOWED_HOSTS above: port 3000 only answers to nginx
  mkdir -p "$MESH_BUILD/nginx"
  launch nginx "$MESH_HOME/nginx/usr/sbin/nginx" -p "$MESH_BUILD/nginx/" -c "$ROOT/config/nginx/nginx.conf" -g "daemon off;"
  wait_for nginx https://localhost:8440/
  echo "All the addresses: https://localhost:8440"
}

token() { # client, account, password
  curl -sf --cacert "$MESH_CA" "$ISSUER/protocol/openid-connect/token" -d grant_type=password -d "client_id=$1" \
    -d "username=$2" --data-urlencode "password=$3" | "$PY" -c 'import json,sys; print(json.load(sys.stdin)["access_token"])'
}

build() {
  export DBT_TRINO_TOKEN; DBT_TRINO_TOKEN=$(token trino-cli dbt "$DBT_PASSWORD")
  # the rules first: a new confidential column is hidden before it is published
  ( cd "$ROOT/dbt" && "$MESH_HOME/venv-dbt/bin/dbt" --quiet parse --profiles-dir . )
  "$PY" "$ROOT/governance/generate_rules.py"
  sleep 6   # Trino reads them again every 5 seconds
  ( cd "$ROOT/dbt" && "$MESH_HOME/venv-dbt/bin/dbt" --quiet build --profiles-dir . )
}

stop() {
  for name in nginx mcp trino keycloak postgres; do
    if running "$name"; then kill -TERM -- "-$(cat "$RUN/$name.pid")"; echo "$name: stopped"; fi
    : > "$RUN/$name.pid"
  done
}

secrets; certs
case "${1:-}" in
  start|build|stop) "$1" ;;
  verify) "$PY" "$ROOT/verify.py" ;;
  *) sed -n '2,5p' "$0"; exit 1 ;;
esac
