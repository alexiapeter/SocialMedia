// cluster/replica_init.js
// Initiates replica set rs0 with 3 members. rs1 has priority 2, so it is the
// preferred primary and takes the role back after a failover.
//
// Run:  docker exec -i rs1 mongosh < replica_init.js

const rsConfig = {
  _id: "rs0",
  members: [
    { _id: 0, host: "rs1:27017", priority: 2 },
    { _id: 1, host: "rs2:27017", priority: 1 },
    { _id: 2, host: "rs3:27017", priority: 1 },
  ],
};

let alreadyInitiated = true;
try {
  rs.status();
} catch (e) {
  alreadyInitiated = false;
}

if (alreadyInitiated) {
  print("rs0 is already initiated");
} else {
  printjson(rs.initiate(rsConfig));
}

print("waiting for the election ...");
for (let i = 0; i < 60; i++) {
  if (db.hello().isWritablePrimary) break;
  sleep(1000);
}

rs.status().members.forEach((m) => print(m.name + " " + m.stateStr));
