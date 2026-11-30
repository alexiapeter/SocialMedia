#!/usr/bin/env python3
"""MongoDB benchmark: loads 1K / 10K / 100K synthetic profiles and times Q1-Q8.

Usage (from the repo root, with `docker compose up -d` running):
    python benchmark/bench_mongo.py                  # 1000 10000 100000
    python benchmark/bench_mongo.py 1000 10000       # selected sizes only
    RUNS=500 python benchmark/bench_mongo.py         # more repetitions

Environment: MONGO_URI (default mongodb://localhost:27018), RUNS (200),
HEAVY_RUNS (30, for the aggregation Q4), WARMUP (5).

For each size: reset social.profiles (keeping the $jsonSchema validator from
mongo/01_create_collection.js if it exists), bulk load, build the indexes from
mongo/02_indexes.js, measure storage, then time each query with random parameters.
WARNING: this drops social.profiles; after the run it holds the largest data set.

Output (same columns as bench_postgres.py, so compare.py can merge them):
    results/mongo_results.csv   size,db,query,mean_ms,p50_ms,p95_ms,runs
    results/mongo_load.csv      size,db,docs,load_s,index_s,data_mb,storage_mb,index_mb
"""

import csv
import math
import os
import random
import statistics
import sys
import time
from pathlib import Path

from pymongo import ASCENDING, GEOSPHERE, TEXT, IndexModel, MongoClient, WriteConcern

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "data"))
from generate_data import (  # noqa: E402
    CITIES, COMPANIES, COUNTRIES, INTERESTS, SEED, WORDS, generate_profiles, make_profile,
)

MONGO_URI = os.environ.get("MONGO_URI", "mongodb://localhost:27018")  # sm_mongo, see docker-compose.yml
DB_NAME = "social"
RUNS = int(os.environ.get("RUNS", 200))
HEAVY_RUNS = int(os.environ.get("HEAVY_RUNS", 30))
WARMUP = int(os.environ.get("WARMUP", 5))
BATCH_SIZE = 1000
DEFAULT_SIZES = [1_000, 10_000, 100_000]
RESULTS_DIR = ROOT / "results"

# Same indexes as mongo/02_indexes.js
INDEXES = [
    IndexModel([("username", ASCENDING)], name="username_unique", unique=True),
    IndexModel([("email", ASCENDING)], name="email_unique", unique=True),
    IndexModel([("location.city", ASCENDING), ("interests", ASCENDING)], name="city_interests"),
    IndexModel([("work.company", ASCENDING)], name="work_company"),
    IndexModel([("location.geo", GEOSPHERE)], name="geo_2dsphere"),
    IndexModel([("displayName", TEXT), ("bio", TEXT)], name="text_name_bio",
               weights={"displayName": 5, "bio": 1}),
    IndexModel([("location.country", ASCENDING)], name="country"),
]

# Writes wait for the on-disk journal, like a PostgreSQL commit waits for the WAL flush
DURABLE = WriteConcern(w=1, j=True)


# ---------------------------------------------------------------------------
# Setup, load, storage
# ---------------------------------------------------------------------------
def reset_collection(db):
    """Drop and recreate profiles, keeping the validator created by 01_create_collection.js."""
    existing = list(db.list_collections(filter={"name": "profiles"}))
    options = existing[0].get("options", {}) if existing else {}
    keep = {k: options[k] for k in ("validator", "validationLevel", "validationAction") if k in options}
    db.drop_collection("profiles")
    if not keep:
        print("  note: no $jsonSchema validator found; run mongo/01_create_collection.js once "
              "to benchmark with validation")
    return db.create_collection("profiles", **keep)


def bulk_load(coll, profiles):
    t0 = time.perf_counter()
    for start in range(0, len(profiles), BATCH_SIZE):
        coll.insert_many(profiles[start:start + BATCH_SIZE], ordered=False)
    return time.perf_counter() - t0


def build_indexes(coll):
    t0 = time.perf_counter()
    coll.create_indexes(INDEXES)
    return time.perf_counter() - t0


def storage_mb(client, coll):
    client.admin.command("fsync")  # flush to disk so storageSize is up to date
    stats = next(coll.aggregate([{"$collStats": {"storageStats": {}}}]))["storageStats"]

    def mb(b):
        return round(b / 1024 / 1024, 2)

    return mb(stats["size"]), mb(stats["storageSize"]), mb(stats["totalIndexSize"])


# ---------------------------------------------------------------------------
# Queries Q1-Q8 (same as mongo/03_queries.js), each taking a Random for parameters
# ---------------------------------------------------------------------------
def make_queries(coll, usernames, size):
    city_names = [c[0] for c in CITIES]
    wcoll = coll.with_options(write_concern=DURABLE)  # Q7, Q8
    # Q8 inserts new, valid profiles; generated up front so generation is not timed
    new_rng = random.Random(SEED + size)
    new_profiles = iter([make_profile(new_rng, size + k) for k in range(WARMUP + RUNS)])

    def q1(r):
        return coll.find_one({"username": r.choice(usernames)})

    def q2(r):
        return list(coll.find(
            {"location.city": r.choice(city_names), "interests": r.choice(INTERESTS)},
            {"username": 1, "displayName": 1, "location.city": 1},
        ).limit(20))

    def q3(r):
        return list(coll.find(
            {"work.company": r.choice(COMPANIES)},
            {"username": 1, "displayName": 1, "work": 1},
        ).limit(20))

    def q4(r):
        return list(coll.aggregate([
            {"$match": {"location.country": r.choice(COUNTRIES)}},
            {"$unwind": "$interests"},
            {"$group": {"_id": "$interests", "users": {"$sum": 1}}},
            {"$sort": {"users": -1}},
            {"$limit": 5},
        ]))

    def q5(r):
        return list(coll.find(
            {"$text": {"$search": r.choice(WORDS)}},
            {"username": 1, "displayName": 1, "score": {"$meta": "textScore"}},
        ).sort([("score", {"$meta": "textScore"})]).limit(20))

    def q6(r):
        _, _, lng, lat = r.choice(CITIES)
        point = {"type": "Point", "coordinates": [lng, lat]}
        return list(coll.find(
            {"location.geo": {"$nearSphere": {"$geometry": point, "$maxDistance": 10_000}}},
            {"username": 1, "location.city": 1},
        ).limit(20))

    def q7(r):
        return wcoll.update_one(
            {"username": r.choice(usernames)},
            {"$addToSet": {"interests": r.choice(INTERESTS)},
             "$inc": {"stats.posts": 1},
             "$currentDate": {"updatedAt": True}},
        )

    def q8(_r):
        return wcoll.insert_one(next(new_profiles))

    # (id, description, function, heavy)
    return [
        ("Q1", "Full profile by username", q1, False),
        ("Q2", "Users in city with interest", q2, False),
        ("Q3", "Users by company", q3, False),
        ("Q4", "Top-5 interests per country", q4, True),
        ("Q5", "Full-text search", q5, False),
        ("Q6", "Nearby users (10 km)", q6, False),
        ("Q7", "Update interest + counters", q7, False),
        ("Q8", "Insert a full profile", q8, False),
    ]


def percentile(sorted_values, p):
    k = max(0, math.ceil(p / 100 * len(sorted_values)) - 1)
    return sorted_values[k]


def time_query(fn, runs, rng):
    for _ in range(WARMUP):
        fn(rng)
    samples = []
    for _ in range(runs):
        t0 = time.perf_counter()
        fn(rng)
        samples.append((time.perf_counter() - t0) * 1000)
    samples.sort()
    return {
        "mean_ms": round(statistics.fmean(samples), 3),
        "p50_ms": round(percentile(samples, 50), 3),
        "p95_ms": round(percentile(samples, 95), 3),
        "runs": runs,
    }


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def write_csv(path, fieldnames, rows):
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def main():
    sizes = [int(a) for a in sys.argv[1:]] or DEFAULT_SIZES
    client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000)
    client.admin.command("ping")
    db = client[DB_NAME]
    print(f"MongoDB {client.server_info()['version']} at {MONGO_URI}, sizes {sizes}, "
          f"runs {RUNS} (heavy {HEAVY_RUNS}), warm-up {WARMUP}")

    query_rows, load_rows = [], []
    for size in sizes:
        print(f"\n=== {size:,} profiles ===")
        t0 = time.perf_counter()
        profiles = generate_profiles(size)
        usernames = [p["username"] for p in profiles]
        print(f"  generated in {time.perf_counter() - t0:.2f} s")

        coll = reset_collection(db)
        load_s = bulk_load(coll, profiles)
        index_s = build_indexes(coll)
        data_mb, store_mb, index_mb = storage_mb(client, coll)
        print(f"  bulk load {load_s:.2f} s, indexes {index_s:.2f} s, "
              f"data {data_mb} MB, storage {store_mb} MB, indexes {index_mb} MB")
        load_rows.append({
            "size": size, "db": "mongodb", "docs": coll.estimated_document_count(),
            "load_s": round(load_s, 3), "index_s": round(index_s, 3),
            "data_mb": data_mb, "storage_mb": store_mb, "index_mb": index_mb,
        })

        rng = random.Random(SEED)
        for qid, desc, fn, heavy in make_queries(coll, usernames, size):
            stats = time_query(fn, HEAVY_RUNS if heavy else RUNS, rng)
            print(f"  {qid} {desc:<30} mean {stats['mean_ms']:>8.3f}  p50 {stats['p50_ms']:>8.3f}  "
                  f"p95 {stats['p95_ms']:>8.3f} ms  ({stats['runs']} runs)")
            query_rows.append({"size": size, "db": "mongodb", "query": qid, **stats})

    RESULTS_DIR.mkdir(exist_ok=True)
    write_csv(RESULTS_DIR / "mongo_results.csv",
              ["size", "db", "query", "mean_ms", "p50_ms", "p95_ms", "runs"], query_rows)
    write_csv(RESULTS_DIR / "mongo_load.csv",
              ["size", "db", "docs", "load_s", "index_s", "data_mb", "storage_mb", "index_mb"], load_rows)
    print(f"\nwrote {RESULTS_DIR / 'mongo_results.csv'} and {RESULTS_DIR / 'mongo_load.csv'}")


if __name__ == "__main__":
    main()
