#!/usr/bin/env bash
# Install everything in ~/trino-mesh (Linux or WSL). No root, no Docker, nothing outside that folder.
set -euo pipefail
export PATH="$HOME/.local/bin:$PATH"
H="${MESH_HOME:-$HOME/trino-mesh}"
TRINO=484; KEYCLOAK=26.8.4; JDK="25.0.5.1+2"; MCP=0.11.0; DBT_TRINO=1.12.0
GH=https://github.com
mkdir -p "$H/dl"; cd "$H/dl"

get() { [ -s "$1" ] || { curl -sSfL --retry 3 -o "$1.part" "$2" && mv "$1.part" "$1"; }; }
get trino-core.tgz    $GH/trinodb/trino/releases/download/$TRINO/trino-server-core-$TRINO.tar.gz & p1=$!
get trino-iceberg.zip $GH/trinodb/trino/releases/download/$TRINO/trino-iceberg-$TRINO.zip & p2=$!
get keycloak.tgz      $GH/keycloak/keycloak/releases/download/$KEYCLOAK/keycloak-$KEYCLOAK.tar.gz & p3=$!
get jdk.tgz "$GH/adoptium/temurin25-binaries/releases/download/jdk-${JDK/+/%2B}/OpenJDK25U-jdk_x64_linux_hotspot_${JDK/+/_}.tar.gz" & p4=$!
get trino-postgresql.zip $GH/trinodb/trino/releases/download/$TRINO/trino-postgresql-$TRINO.zip & p5=$!
for p in $p1 $p2 $p3 $p4 $p5; do wait $p; done  # `wait` alone would hide a failure
cd "$H"

# archive, folder, program that proves it is complete
untar() { [ -x "$2/$3" ] || { mkdir -p "$2" && tar xzf "dl/$1" -C "$2" --strip-components=1; }; }
untar jdk.tgz jdk bin/java & p1=$!
untar keycloak.tgz keycloak bin/kc.sh & p2=$!
untar trino-core.tgz trino bin/launcher & p3=$!
for p in $p1 $p2 $p3; do wait $p; done
if [ ! -d trino/plugin/iceberg ]; then
  mkdir -p trino/plugin; unzip -qo dl/trino-iceberg.zip -d trino/plugin
  mv trino/plugin/trino-iceberg-$TRINO trino/plugin/iceberg
fi
if [ ! -d trino/plugin/postgresql ]; then
  unzip -qo dl/trino-postgresql.zip -d trino/plugin
  mv trino/plugin/trino-postgresql-$TRINO trino/plugin/postgresql
fi
# PostgreSQL: the packages of Ubuntu, unpacked here. Not installed: no root, no system service.
if [ ! -x postgres/usr/lib/postgresql/16/bin/postgres ]; then
  mkdir -p dl/deb; ( cd dl/deb && apt-get download -q postgresql-16 postgresql-client-16 libpq5 )
  for deb in dl/deb/*.deb; do dpkg -x "$deb" postgres; done
fi
if [ ! -x nginx/usr/sbin/nginx ]; then
  mkdir -p dl/deb-nginx; ( cd dl/deb-nginx && apt-get download -q nginx )
  dpkg -x dl/deb-nginx/nginx_*.deb nginx
fi
[ -d venv-mcp ] || uv venv -q --python 3.12 venv-mcp
uv pip install -q --python venv-mcp/bin/python "akko-mcp-trino==$MCP"
[ -d venv-dbt ] || uv venv -q --python 3.12 venv-dbt
uv pip install -q --python venv-dbt/bin/python "dbt-trino==$DBT_TRINO" pyyaml
echo "Installed in $H"
