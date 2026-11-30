// mongo/02_indexes.js
// Indexes for social.profiles. Every index serves a real query (see 03_queries.js):
// each one speeds up reads but slows down writes and uses RAM.
//
// Run:  docker exec -i sm_mongo mongosh social < mongo/02_indexes.js

const indexes = [
  // [key, options, query it serves]
  [{ username: 1 }, { name: "username_unique", unique: true }, "Q1 profile page, Q7 update, uniqueness"],
  [{ email: 1 }, { name: "email_unique", unique: true }, "login, no duplicate accounts"],
  [{ "location.city": 1, interests: 1 }, { name: "city_interests" }, "Q2 users in a city with an interest (compound + multikey)"],
  [{ "work.company": 1 }, { name: "work_company" }, "Q3 users by company (multikey on embedded array)"],
  [{ "location.geo": "2dsphere" }, { name: "geo_2dsphere" }, "Q6 nearby users"],
  [{ displayName: "text", bio: "text" }, { name: "text_name_bio", weights: { displayName: 5, bio: 1 } }, "Q5 full-text user search"],
  [{ "location.country": 1 }, { name: "country" }, "Q4 top interests per country ($match)"],
];

for (const [key, options, purpose] of indexes) {
  const t0 = Date.now();
  db.profiles.createIndex(key, options);
  print(`${options.name.padEnd(18)} ${String(Date.now() - t0).padStart(6)} ms   ${purpose}`);
}

print("\nindexes on social.profiles:");
db.profiles.getIndexes().forEach((ix) => print("  " + ix.name.padEnd(18) + " " + JSON.stringify(ix.key)));

const collStats = db.profiles.stats({ scale: 1024 });
print(`\ndocuments: ${collStats.count}, data: ${collStats.size} KB, storage: ${collStats.storageSize} KB, indexes: ${collStats.totalIndexSize} KB`);
printjson(collStats.indexSizes);
