#!/usr/bin/env python3
"""Loads the three synthetic data sets into separate collections, side by side:

    social.profiles_1k      1,000 profiles
    social.profiles_10k    10,000 profiles
    social.profiles_100k  100,000 profiles

Same generator and seed as the benchmark, same indexes as mongo/02_indexes.js, and
the $jsonSchema validator copied from social.profiles (mongo/01_create_collection.js).
social.profiles itself is not touched.

Usage (from the repo root, with `docker compose up -d mongo` running):
    python mongo/load_datasets.py
    MONGO_URI=mongodb://host:port python mongo/load_datasets.py
"""

import os
import sys
import time
from pathlib import Path

from pymongo import MongoClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "data"))
sys.path.insert(0, str(ROOT / "benchmark"))
from generate_data import generate_profiles  # noqa: E402
from bench_mongo import INDEXES  # noqa: E402

MONGO_URI = os.environ.get("MONGO_URI", "mongodb://localhost:27018")  # sm_mongo
DB_NAME = "social"
DATASETS = [("profiles_1k", 1_000), ("profiles_10k", 10_000), ("profiles_100k", 100_000)]
BATCH_SIZE = 1000


def validator_options(db):
    """Validator settings of social.profiles, if 01_create_collection.js has been run."""
    existing = list(db.list_collections(filter={"name": "profiles"}))
    options = existing[0].get("options", {}) if existing else {}
    return {k: options[k] for k in ("validator", "validationLevel", "validationAction") if k in options}


def main():
    client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000)
    client.admin.command("ping")
    db = client[DB_NAME]
    print(f"MongoDB {client.server_info()['version']} at {MONGO_URI}")

    validation = validator_options(db)
    if not validation:
        print("note: social.profiles has no validator; run mongo/01_create_collection.js first "
              "to load the data sets with $jsonSchema validation")

    for name, size in DATASETS:
        db.drop_collection(name)
        coll = db.create_collection(name, **validation)

        t0 = time.perf_counter()
        profiles = generate_profiles(size)
        for start in range(0, size, BATCH_SIZE):
            coll.insert_many(profiles[start:start + BATCH_SIZE], ordered=False)
        load_s = time.perf_counter() - t0

        t0 = time.perf_counter()
        coll.create_indexes(INDEXES)
        index_s = time.perf_counter() - t0

        print(f"{DB_NAME}.{name:<14} {coll.count_documents({}):>7,} profiles   "
              f"generate + load {load_s:5.2f} s   indexes {index_s:5.2f} s")


if __name__ == "__main__":
    main()
