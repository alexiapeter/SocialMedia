#!/usr/bin/env bash
# cluster/replica_failover.sh
# Kills the current primary (a crash, no clean step-down), watches the automatic election, checks that a
# w:"majority" write survived, then restarts the old primary (rs1 has priority 2,
# so it catches up from the oplog and becomes primary again).
#
# Run (from cluster/, after replica_init.js):  ./replica_failover.sh
# The output is also saved to ../results/replica_failover_log.txt

set -euo pipefail
cd "$(dirname "$0")"

LOG=../results/replica_failover_log.txt
mkdir -p ../results
exec > >(tee "$LOG") 2>&1

NODES=(rs1 rs2 rs3)
RS_URI="mongodb://rs1:27017,rs2:27017,rs3:27017/social?replicaSet=rs0"

is_running() { [ "$(docker inspect -f '{{.State.Running}}' "$1" 2>/dev/null)" = "true" ]; }

# run mongosh inside the first member that is still running
msh() {
  for n in "${NODES[@]}"; do
    if is_running "$n"; then
      docker exec "$n" mongosh --quiet "$@"
      return
    fi
  done
  echo "no running replica set member" >&2
  return 1
}

show_status() { msh --eval 'rs.status().members.forEach(m => print(m.name + " " + m.stateStr))'; }
primary()     { msh --eval 'const p = db.hello().primary; print(p ? p.split(":")[0] : "")'; }

echo "== Replica set before failover"
show_status
OLD=$(primary)
if [ -z "$OLD" ]; then echo "no primary: run replica_init.js first"; exit 1; fi

echo
echo "== Writing a document with w:\"majority\""
msh "$RS_URI" --eval 'db.failover_test.replaceOne({ _id: "before-failover" }, { at: new Date() }, { upsert: true, writeConcern: { w: "majority" } }); print("ok")'

echo
echo "Killing primary $OLD (simulated crash) ..."
docker kill "$OLD" >/dev/null
START=$(date +%s)

NEW=""
while true; do
  sleep 1
  NEW=$(primary || true)
  if [ -n "$NEW" ] && [ "$NEW" != "$OLD" ]; then break; fi
  if [ $(( $(date +%s) - START )) -gt 60 ]; then echo "no new primary after 60 s"; exit 1; fi
done
echo "New primary: $NEW (elected after ~$(( $(date +%s) - START )) s)"
show_status

echo
echo "== Data and writes after failover"
msh "$RS_URI" --eval '
  const doc = db.failover_test.findOne({ _id: "before-failover" });
  print("majority write from before the failover: " + (doc ? "present" : "MISSING"));
  db.failover_test.replaceOne({ _id: "after-failover" }, { at: new Date() }, { upsert: true, writeConcern: { w: "majority" } });
  print("write after failover accepted by " + db.hello().primary);'

echo
echo "Restarting $OLD ..."
docker start "$OLD" >/dev/null
for _ in $(seq 1 60); do
  sleep 1
  if [ "$(primary || true)" = "rs1" ]; then break; fi
done
echo "== Replica set after $OLD rejoined"
show_status
