// cluster/replica_demo.js
// Writes a profile on the primary with writeConcern w:"majority" and shows the
// replica set state: member roles, the oplog entry and the replication lag.
//
// Run:  docker exec -i rs1 mongosh < replica_demo.js   (rs1 is the primary)

db = db.getSiblingDB("social");

const hello = db.hello();
print(`connected to ${hello.me}, primary is ${hello.primary}`);

// w:"majority" -> acknowledged only when 2 of 3 members have the write,
// so it survives a failover (the default write concern since MongoDB 5.0).
const t0 = Date.now();
const writeRes = db.profiles.replaceOne(
  { username: "replica.demo" },
  {
    username: "replica.demo",
    email: "replica.demo@example.com",
    displayName: "Replica Demo",
    location: { city: "Bucharest", country: "Romania", geo: { type: "Point", coordinates: [26.1025, 44.4268] } },
    interests: ["databases", "replication"],
    stats: { followers: 0, following: 0, posts: 0 },
    createdAt: new Date(),
  },
  { upsert: true, writeConcern: { w: "majority", wtimeout: 5000 } },
);
print(`write acknowledged by a majority in ${Date.now() - t0} ms`);
printjson(db.profiles.findOne({ username: "replica.demo" }));

// The primary records every write in the oplog; secondaries replay it.
print("\nlatest oplog entry for social.profiles:");
const entry = db.getSiblingDB("local").oplog.rs.find({ ns: "social.profiles" }).sort({ $natural: -1 }).limit(1).next();
printjson({ ts: entry.ts, op: entry.op, ns: entry.ns, wall: entry.wall });

// rs.status() reports secondaries' optimes from heartbeats (every 2 s);
// wait for one so the lag below reflects the write we just made.
sleep(2500);

print("\nrs.status():");
rs.status().members.forEach((m) => print(`  ${m.name.padEnd(10)} ${m.stateStr.padEnd(10)} health=${m.health} optime=${m.optimeDate ? m.optimeDate.toISOString() : "-"}`));

print("\nreplication lag:");
rs.printSecondaryReplicationInfo();
