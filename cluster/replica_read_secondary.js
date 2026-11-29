// cluster/replica_read_secondary.js
// Reads the document written by replica_demo.js from a SECONDARY, and shows
// that a secondary refuses writes.
//
// Run:  docker exec -i rs2 mongosh < replica_read_secondary.js

// Without a secondary read preference a secondary answers NotPrimaryNoSecondaryOk.
db.getMongo().setReadPref("secondary");
db = db.getSiblingDB("social");

const hello = db.hello();
print(`connected to ${hello.me}: isWritablePrimary=${hello.isWritablePrimary}, secondary=${hello.secondary}, primary is ${hello.primary}`);

const doc = db.profiles.findOne({ username: "replica.demo" });
if (doc) {
  print("\ndocument replicated to this secondary:");
  printjson(doc);
} else {
  print("\ndocument not found: run replica_demo.js on the primary first");
}

print("\ndocuments in social.profiles on this member: " + db.profiles.countDocuments({}));

// Writes always go to the primary
try {
  db.profiles.insertOne({ username: "write.on.secondary", email: "x@example.com", displayName: "x", createdAt: new Date() });
  print("UNEXPECTED: write accepted on a secondary");
} catch (e) {
  print("write on secondary refused: " + (e.codeName || e.message));
}

// readPreference "secondary" / "nearest" spreads reads over the members, but the
// data can be slightly stale (asynchronous replication).
