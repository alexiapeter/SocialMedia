// mongo/03_queries.js
// Demo queries Q1-Q8 on social.profiles, followed by explain("executionStats").
//
// Run:  docker exec -i sm_mongo mongosh social < mongo/03_queries.js
// (after 01_create_collection.js, the data load and 02_indexes.js)
//
//  #   feature                     MongoDB
//  Q1  profile page                findOne({username})
//  Q2  city + interest             find({"location.city", interests})
//  Q3  users by company            find({"work.company"})
//  Q4  top interests per country   aggregate($match, $unwind, $group, $sort, $limit)
//  Q5  text search                 $text
//  Q6  nearby users                $nearSphere (2dsphere)
//  Q7  update profile              one atomic updateOne ($addToSet, $inc, $currentDate)
//  Q8  create profile              one insertOne

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------
function run(id, title, fn, preview) {
  print(`\n=== ${id}: ${title} ===`);
  const t0 = Date.now();
  const result = fn();
  const ms = Date.now() - t0;
  const rows = Array.isArray(result) ? result : [result];
  print(`${rows.length} result(s) in ${ms} ms`);
  rows.slice(0, preview === undefined ? 3 : preview).forEach((r) => printjson(r));
}

// "IXSCAN(city_interests) <- FETCH <- LIMIT" style summary of a winning plan
function planStages(node, out) {
  out = out || [];
  if (!node || typeof node !== "object") return out;
  if (node.queryPlan) return planStages(node.queryPlan, out);
  if (node.inputStage) planStages(node.inputStage, out);
  if (Array.isArray(node.inputStages)) node.inputStages.forEach((s) => planStages(s, out));
  if (node.stage) out.push(node.indexName ? `${node.stage}(${node.indexName})` : node.stage);
  return out;
}

function explainSummary(exp) {
  const es = exp.executionStats;
  return {
    // de-duplicated: $nearSphere repeats IXSCAN -> FETCH once per search ring
    plan: [...new Set(planStages(exp.queryPlanner.winningPlan))].join(" -> "),
    nReturned: es.nReturned,
    totalKeysExamined: es.totalKeysExamined,
    totalDocsExamined: es.totalDocsExamined,
    executionTimeMillis: es.executionTimeMillis,
  };
}

// ---------------------------------------------------------------------------
// Parameters come from an existing document, so the script works on any data set
// ---------------------------------------------------------------------------
const sample = db.profiles.findOne({ "interests.0": { $exists: true }, "work.0": { $exists: true }, "location.geo": { $exists: true } });
if (!sample) {
  print("No suitable profile found: run 01_create_collection.js and load the data first.");
  quit(1);
}

const P = {
  username: sample.username,
  city: sample.location.city,
  country: sample.location.country,
  interest: sample.interests[0],
  company: sample.work[0].company,
  geo: sample.location.geo,
  word: ((sample.bio || "").split(/\W+/).find((w) => w.length > 3)) || sample.interests[0],
};
print("query parameters:");
printjson(P);

// ---------------------------------------------------------------------------
// Q1 - profile page: one indexed read returns the whole profile
// ---------------------------------------------------------------------------
run("Q1", "full profile by username", () => db.profiles.findOne({ username: P.username }), 1);

// ---------------------------------------------------------------------------
// Q2 - users in a city with a given interest (compound + multikey index)
// ---------------------------------------------------------------------------
run("Q2", `users in ${P.city} interested in "${P.interest}"`, () => db.profiles.find({ "location.city": P.city, interests: P.interest }, { _id: 0, username: 1, displayName: 1, "location.city": 1 }).limit(20).toArray());

// ---------------------------------------------------------------------------
// Q3 - users who worked at a company (multikey index on the embedded array)
// ---------------------------------------------------------------------------
run("Q3", `users who worked at "${P.company}"`, () => db.profiles.find({ "work.company": P.company }, { _id: 0, username: 1, displayName: 1, work: 1 }).limit(20).toArray());

// ---------------------------------------------------------------------------
// Q4 - top-5 interests in a country
// ---------------------------------------------------------------------------
const q4Pipeline = [
  { $match: { "location.country": P.country } },
  { $unwind: "$interests" },
  { $group: { _id: "$interests", users: { $sum: 1 } } },
  { $sort: { users: -1 } },
  { $limit: 5 },
];
run("Q4", `top-5 interests in ${P.country}`, () => db.profiles.aggregate(q4Pipeline).toArray(), 5);

// ---------------------------------------------------------------------------
// Q5 - full-text search on displayName (weight 5) and bio (weight 1)
// ---------------------------------------------------------------------------
run("Q5", `text search for "${P.word}"`, () => db.profiles.find({ $text: { $search: P.word } }, { _id: 0, username: 1, displayName: 1, score: { $meta: "textScore" } }).sort({ score: { $meta: "textScore" } }).limit(20).toArray());

// ---------------------------------------------------------------------------
// Q6 - nearby users within 10 km (2dsphere)
// ---------------------------------------------------------------------------
run("Q6", `users within 10 km of ${P.city}`, () => db.profiles.find({ "location.geo": { $nearSphere: { $geometry: P.geo, $maxDistance: 10000 } } }, { _id: 0, username: 1, "location.city": 1 }).limit(20).toArray());

// ---------------------------------------------------------------------------
// Q7 - update a profile: one atomic single-document update
// (SQL: one statement whose CTEs touch 3 tables, see sql/queries.sql)
// ---------------------------------------------------------------------------
run("Q7", `add interest + bump counters for ${P.username}`, () => db.profiles.updateOne(
  { username: P.username },
  { $addToSet: { interests: "travel" }, $inc: { "stats.posts": 1 }, $currentDate: { updatedAt: true } },
));

// ---------------------------------------------------------------------------
// Q8 - create a profile: one insertOne (SQL: one statement inserting into up to 7 tables)
// The demo profile is removed afterwards so the data set stays unchanged.
// ---------------------------------------------------------------------------
const newUsername = "demo_" + Date.now();
run("Q8", "insert a full profile", () => db.profiles.insertOne({
  username: newUsername,
  email: newUsername + "@example.com",
  displayName: "Demo User",
  bio: "Created by 03_queries.js",
  birthDate: ISODate("2000-01-01"),
  verified: false,
  location: { city: P.city, country: P.country, geo: P.geo },
  interests: ["music", "travel"],
  education: [{ school: "Demo University", degree: "BSc", startYear: 2018, endYear: 2021 }],
  work: [{ company: P.company, title: "Intern", startYear: 2022, endYear: null }],
  links: [{ kind: "website", url: "https://demo.example.com" }],
  privacy: { visibility: "public", showEmail: false, showBirthDate: false, whoCanMessage: "everyone" },
  stats: { followers: 0, following: 0, posts: 0 },
  createdAt: new Date(),
  updatedAt: new Date(),
}));
const cleanup = db.profiles.deleteOne({ username: newUsername });

// ---------------------------------------------------------------------------
// explain("executionStats"): which plan did each query use?
// ---------------------------------------------------------------------------
print("\n=== explain(\"executionStats\") ===");
const explained = [
  ["Q1", db.profiles.find({ username: P.username }).limit(1)],
  ["Q2", db.profiles.find({ "location.city": P.city, interests: P.interest }).limit(20)],
  ["Q3", db.profiles.find({ "work.company": P.company }).limit(20)],
  ["Q5", db.profiles.find({ $text: { $search: P.word } }).limit(20)],
  ["Q6", db.profiles.find({ "location.geo": { $nearSphere: { $geometry: P.geo, $maxDistance: 10000 } } }).limit(20)],
];
for (const [id, cursor] of explained) {
  print(id + ":");
  printjson(explainSummary(cursor.explain("executionStats")));
}

// Q2 in detail: IXSCAN on the compound index vs. a forced COLLSCAN
print("\nQ2 with the city_interests index (IXSCAN):");
printjson(explainSummary(db.profiles.find({ "location.city": P.city, interests: P.interest }).explain("executionStats")));
print("Q2 without index, forced with hint({$natural: 1}) (COLLSCAN):");
printjson(explainSummary(db.profiles.find({ "location.city": P.city, interests: P.interest }).hint({ $natural: 1 }).explain("executionStats")));
