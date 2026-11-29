// cluster/sharding_setup.js
// Adds the 2 shards, shards social.profiles on { username: "hashed" },
// inserts 20,000 profiles and prints how they are distributed.
//
// Run by sharding_init.sh:  docker exec -i mongos mongosh --quiet < sharding_setup.js
//
// Shard key { username: "hashed" }:
//   - high cardinality: every username is different
//   - even distribution: hashing spreads new sign-ups over all shards
//     (a monotonic key such as createdAt with range sharding -> hot last chunk)
//   - targeted queries: profile by username goes to exactly one shard

const SHARDS = ["shard1RS/shard1:27017", "shard2RS/shard2:27017"];
const existingShards = db.adminCommand({ listShards: 1 }).shards.map((s) => s._id);
for (const s of SHARDS) {
  if (existingShards.includes(s.split("/")[0])) {
    print("shard already added: " + s);
  } else {
    const added = sh.addShard(s);
    print("added shard " + s);
  }
}

db = db.getSiblingDB("social");
const droppedProfiles = db.profiles.drop();
const enabled = sh.enableSharding("social");
const sharded = sh.shardCollection("social.profiles", { username: "hashed" });
print("\nsharded social.profiles on { username: \"hashed\" }");

// ---------------------------------------------------------------------------
// Unique indexes on a sharded collection must have the shard key as a prefix
// ---------------------------------------------------------------------------
const ux = db.profiles.createIndex({ username: 1 }, { unique: true });
print("unique index { username: 1 }: created");
try {
  db.profiles.createIndex({ email: 1 }, { unique: true });
  print("unique index { email: 1 }: created");
} catch (e) {
  print("unique index { email: 1 }: refused -> " + e.message);
  print("  fix: an `emails` collection with _id = email, written with the profile in a transaction");
}
const cityIx = db.profiles.createIndex({ "location.city": 1 });

// ---------------------------------------------------------------------------
// 20,000 synthetic profiles (seeded PRNG -> the same data on every run)
// ---------------------------------------------------------------------------
function mulberry32(seed) {
  return function () {
    seed |= 0;
    seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
const rand = mulberry32(42);
const pick = (arr) => arr[Math.floor(rand() * arr.length)];

const CITIES = [
  ["Paris", "France", 2.3522, 48.8566], ["Lyon", "France", 4.8357, 45.764],
  ["Berlin", "Germany", 13.405, 52.52], ["Munich", "Germany", 11.582, 48.1351],
  ["Madrid", "Spain", -3.7038, 40.4168], ["Barcelona", "Spain", 2.1734, 41.3851],
  ["Rome", "Italy", 12.4964, 41.9028], ["Milan", "Italy", 9.19, 45.4642],
  ["Bucharest", "Romania", 26.1025, 44.4268], ["Cluj-Napoca", "Romania", 23.6236, 46.7712],
  ["London", "United Kingdom", -0.1276, 51.5072], ["Amsterdam", "Netherlands", 4.9041, 52.3676],
  ["Vienna", "Austria", 16.3738, 48.2082], ["Prague", "Czechia", 14.4378, 50.0755],
  ["Warsaw", "Poland", 21.0122, 52.2297], ["Lisbon", "Portugal", -9.1393, 38.7223],
  ["Brussels", "Belgium", 4.3517, 50.8503], ["Budapest", "Hungary", 19.0402, 47.4979],
  ["Athens", "Greece", 23.7275, 37.9838], ["Stockholm", "Sweden", 18.0686, 59.3293],
];
const INTERESTS = ["music", "travel", "photography", "gaming", "football", "cooking", "reading", "hiking", "movies", "tech", "art", "fitness"];

function makeProfile(i) {
  const [city, country, lng, lat] = pick(CITIES);
  const username = "user" + i;
  const interests = [...new Set(Array.from({ length: 1 + Math.floor(rand() * 5) }, () => pick(INTERESTS)))];
  return {
    username,
    email: username + "@example.com",
    displayName: "User " + i,
    location: { city, country, geo: { type: "Point", coordinates: [lng + (rand() - 0.5) * 0.2, lat + (rand() - 0.5) * 0.2] } },
    interests,
    stats: { followers: Math.floor(rand() * 5000), following: Math.floor(rand() * 500), posts: Math.floor(rand() * 300) },
    createdAt: new Date(),
  };
}

const TOTAL = 20000;
const BATCH = 1000;
const tLoad = Date.now();
for (let start = 0; start < TOTAL; start += BATCH) {
  const docs = [];
  for (let i = start; i < start + BATCH; i++) docs.push(makeProfile(i));
  const batchResult = db.profiles.insertMany(docs, { ordered: false });
}
print(`\ninserted ${TOTAL} profiles through mongos in ${Date.now() - tLoad} ms`);

// ---------------------------------------------------------------------------
// Distribution over the shards
// ---------------------------------------------------------------------------
print("\ndocuments per shard:");
const total = db.profiles.countDocuments({});
db.profiles.aggregate([{ $collStats: { count: {} } }]).forEach((s) => print(`  ${s.shard}: ${s.count.toLocaleString("en-US")} docs (${((100 * s.count) / total).toFixed(1)} %)`));

print("\nchunks per shard:");
const collUuid = db.getSiblingDB("config").collections.findOne({ _id: "social.profiles" }).uuid;
db.getSiblingDB("config").chunks.aggregate([{ $match: { uuid: collUuid } }, { $group: { _id: "$shard", chunks: { $sum: 1 } } }, { $sort: { _id: 1 } }]).forEach((c) => print(`  ${c._id}: ${c.chunks} chunk(s)`));

print("\ngetShardDistribution():");
db.profiles.getShardDistribution();
