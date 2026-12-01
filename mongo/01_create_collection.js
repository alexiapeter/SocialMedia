// mongo/01_create_collection.js
// Document model for the social media user profile:
// collection with $jsonSchema validation + an example document.
//
// Run:  docker exec -i sm_mongo mongosh social < mongo/01_create_collection.js
//
// Modelling decisions
//   interests, education, work, links -> embedded arrays (small, bounded by maxItems, shown with the profile)
//   privacy, stats, location          -> embedded sub-documents (1:1, read together)
//   location.geo                      -> GeoJSON Point (2dsphere index, nearby users)
//   posts, followers, messages        -> NOT embedded (unbounded, 16 MB document limit); separate collections
//
// New optional fields can be added at any time without a migration: the schema
// does not forbid extra properties (no additionalProperties: false).
// validationLevel "moderate": inserts and updates of valid documents are checked;
// updates to documents that were already invalid are not.

const dropped = db.profiles.drop();

const profileSchema = {
  bsonType: "object",
  title: "User profile",
  required: ["username", "email", "displayName", "createdAt"],
  properties: {
    _id: { bsonType: "objectId" },
    username: { bsonType: "string", pattern: "^[a-z0-9_.]{3,30}$", description: "lowercase handle, unique" },
    email: { bsonType: "string", pattern: "^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$" },
    displayName: { bsonType: "string", minLength: 1, maxLength: 80 },
    bio: { bsonType: "string", maxLength: 1000 },
    birthDate: { bsonType: "date" },
    verified: { bsonType: "bool" },

    location: {
      bsonType: "object",
      properties: {
        city: { bsonType: "string" },
        country: { bsonType: "string" },
        geo: {
          bsonType: "object",
          required: ["type", "coordinates"],
          properties: {
            type: { enum: ["Point"] },
            coordinates: {
              bsonType: "array",
              minItems: 2,
              maxItems: 2,
              items: { bsonType: "number" },
              description: "[longitude, latitude]",
            },
          },
        },
      },
    },

    interests: { bsonType: "array", maxItems: 20, uniqueItems: true, items: { bsonType: "string" } },

    education: {
      bsonType: "array",
      maxItems: 10,
      items: {
        bsonType: "object",
        required: ["school"],
        properties: {
          school: { bsonType: "string" },
          degree: { bsonType: "string" },
          startYear: { bsonType: "number" },
          endYear: { bsonType: ["number", "null"] },
        },
      },
    },

    work: {
      bsonType: "array",
      maxItems: 10,
      items: {
        bsonType: "object",
        required: ["company", "title"],
        properties: {
          company: { bsonType: "string" },
          title: { bsonType: "string" },
          startYear: { bsonType: "number" },
          endYear: { bsonType: ["number", "null"], description: "null = current job" },
        },
      },
    },

    links: {
      bsonType: "array",
      maxItems: 10,
      items: {
        bsonType: "object",
        required: ["kind", "url"],
        properties: {
          kind: { bsonType: "string" },
          url: { bsonType: "string", pattern: "^https?://" },
        },
      },
    },

    privacy: {
      bsonType: "object",
      properties: {
        visibility: { enum: ["public", "followers", "private"] },
        showEmail: { bsonType: "bool" },
        showBirthDate: { bsonType: "bool" },
        whoCanMessage: { enum: ["everyone", "followers", "nobody"] },
      },
    },

    stats: {
      bsonType: "object",
      required: ["followers", "following", "posts"],
      properties: {
        followers: { bsonType: "number", minimum: 0 },
        following: { bsonType: "number", minimum: 0 },
        posts: { bsonType: "number", minimum: 0 },
      },
    },

    createdAt: { bsonType: "date" },
    updatedAt: { bsonType: "date" },
  },
};

const created = db.createCollection("profiles", {
  validator: { $jsonSchema: profileSchema },
  validationLevel: "moderate",
  validationAction: "error",
});
print("created collection social.profiles with $jsonSchema validation");

// ---------------------------------------------------------------------------
// Example document: one complete profile = one document
// ---------------------------------------------------------------------------
const example = {
  username: "ana.popescu",
  email: "ana.popescu@example.com",
  displayName: "Ana Popescu",
  bio: "Software engineer who loves hiking, photography and good coffee.",
  birthDate: ISODate("1997-05-14"),
  verified: false,
  location: {
    city: "Bucharest",
    country: "Romania",
    geo: { type: "Point", coordinates: [26.1025, 44.4268] },
  },
  interests: ["hiking", "photography", "coffee", "databases"],
  education: [
    { school: "University of Bucharest", degree: "BSc Computer Science", startYear: 2016, endYear: 2019 },
    { school: "Politehnica University of Bucharest", degree: "MSc Big Data", startYear: 2019, endYear: 2021 },
  ],
  work: [
    { company: "Acme Software", title: "Junior Developer", startYear: 2019, endYear: 2021 },
    { company: "Northwind", title: "Backend Engineer", startYear: 2021, endYear: null },
  ],
  links: [
    { kind: "github", url: "https://github.com/ana-example" },
    { kind: "website", url: "https://ana.example.com" },
  ],
  privacy: { visibility: "public", showEmail: false, showBirthDate: true, whoCanMessage: "followers" },
  stats: { followers: 1280, following: 312, posts: 87 },
  createdAt: ISODate("2021-01-15T10:00:00Z"),
  updatedAt: new Date(),
};

const inserted = db.profiles.insertOne(example);
print("inserted example document " + inserted.insertedId);
printjson(db.profiles.findOne({ _id: inserted.insertedId }));

// ---------------------------------------------------------------------------
// Flexible schema: a new optional field is accepted without any migration
// ---------------------------------------------------------------------------
const flexible = db.profiles.insertOne({
  username: "mihai.ionescu",
  email: "mihai.ionescu@example.com",
  displayName: "Mihai Ionescu",
  pronouns: "he/him",
  stats: { followers: 3, following: 10, posts: 0 },
  createdAt: new Date(),
});
print("\nnew optional field 'pronouns' accepted: " + flexible.insertedId);

// ---------------------------------------------------------------------------
// Validation: this document breaks several rules and is rejected
// ---------------------------------------------------------------------------
try {
  db.profiles.insertOne({
    username: "Bad Name!",
    email: "not-an-email",
    displayName: "Bad",
    stats: { followers: -5, following: 0, posts: 0 },
    createdAt: new Date(),
  });
  print("UNEXPECTED: invalid document was accepted");
} catch (e) {
  print("\ninvalid document rejected: " + (e.codeName || e.code));
  if (e.errInfo && e.errInfo.details) printjson(e.errInfo.details.schemaRulesNotSatisfied);
}
