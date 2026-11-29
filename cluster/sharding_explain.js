// cluster/sharding_explain.js
// Shows how mongos routes queries: a query on the shard key goes to ONE shard
// (SINGLE_SHARD), any other query is sent to all shards (SHARD_MERGE, scatter-gather).
//
// Run:  docker exec -i mongos mongosh --quiet < sharding_explain.js
// To save the output:  ... < sharding_explain.js | tee ../results/shard_routing_log.txt

db = db.getSiblingDB("social");

function routing(label, filter) {
  const exp = db.profiles.find(filter).explain("executionStats");
  const plan = exp.queryPlanner.winningPlan;
  const shards = (plan.shards || []).map((s) => s.shardName);
  print(`${label.padEnd(36)} -> ${plan.stage}, ${shards.length} shard(s) contacted (${shards.join(", ")})`);
  const perShard = exp.executionStats.executionStages.shards || [];
  perShard.forEach((s) => print(`      ${s.shardName}: returned ${s.nReturned}, keys examined ${s.totalKeysExamined}, docs examined ${s.totalDocsExamined}`));
}

print("query routing through mongos (shard key { username: \"hashed\" }):\n");
routing('find({ username: "user42" })', { username: "user42" });
routing('find({ "location.city": "Paris" })', { "location.city": "Paris" });

// Aggregations without the shard key also run on every shard; the partial
// results are merged (on mongos or on one shard).
const agg = db.profiles.explain("queryPlanner").aggregate([{ $group: { _id: "$location.country", users: { $sum: 1 } } }]);
print(`\naggregate $group by country             -> mergeType ${agg.mergeType}, shards: ${Object.keys(agg.shards || {}).join(", ")}`);
