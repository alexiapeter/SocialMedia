#!/usr/bin/env bash
# cluster/sharding_init.sh
# Initiates the config server and shard replica sets, then runs sharding_setup.js
# on mongos (adds the shards, shards social.profiles, inserts 20,000 profiles).
#
# Run (from cluster/, after `docker compose -p smsh -f docker-compose.sharded.yml up -d`):
#   ./sharding_init.sh
# The setup output is also saved to ../results/shard_distribution_log.txt

set -euo pipefail
cd "$(dirname "$0")"

wait_for() {
  echo "waiting for $1 ..."
  for _ in $(seq 1 120); do
    if docker exec "$1" mongosh --quiet --eval 'db.adminCommand({ ping: 1 }).ok' >/dev/null 2>&1; then return 0; fi
    sleep 1
  done
  echo "$1 is not reachable" >&2
  exit 1
}

# init_rs <container> <replica set name> [extra config fields]
init_rs() {
  local container=$1 name=$2 extra=${3:-}
  wait_for "$container"
  docker exec "$container" mongosh --quiet --eval "
    try { rs.status(); print('$name already initiated'); }
    catch (e) { rs.initiate({ _id: '$name', $extra members: [{ _id: 0, host: '$container:27017' }] }); }
    while (!db.hello().isWritablePrimary) sleep(500);
    print('$name ready, primary ' + db.hello().me);"
}

init_rs configsvr configRS "configsvr: true,"
init_rs shard1 shard1RS
init_rs shard2 shard2RS

# mongos may have exited while the config server was not yet initiated
docker start mongos >/dev/null 2>&1 || true
wait_for mongos

mkdir -p ../results
# --eval (instead of piping on stdin) keeps shell prompts out of the log
docker exec mongos mongosh --quiet --eval "$(cat sharding_setup.js)" | tee ../results/shard_distribution_log.txt
