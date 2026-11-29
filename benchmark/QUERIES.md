# Benchmark queries (shared spec)

`bench_mongo.py` and `bench_postgres.py` implement **exactly** these queries, so the comparison is fair.
The demo versions with fixed values are `mongo/03_queries.js` and `sql/queries.sql`.

## Rules

- Data: `data/generate_data.py`, `generate_profiles(size)` with the default seed (`SEED = 42`). Sizes: 1,000 / 10,000 / 100,000.
- For each size: reset the database, bulk load, then build the indexes (load and index build are timed separately).
- Parameters: one `random.Random(SEED)` per size, drawing from `CITIES`, `INTERESTS`, `COMPANIES`, `COUNTRIES`, `WORDS` or the loaded usernames, in the same order on both sides.
- 5 warm-up runs (`WARMUP`), then `RUNS` = 200 timed runs; Q4 uses `HEAVY_RUNS` = 30.
- A run is timed from sending the query until **all result rows are in the client**.
- p50/p95: nearest-rank percentile (`ceil(p/100 * n) - 1` on the sorted samples).
- Output:
  - `results/<db>_results.csv`: `size,db,query,mean_ms,p50_ms,p95_ms,runs` (query = `Q1` … `Q8`)
  - `results/<db>_load.csv`: `size,db,docs,load_s,index_s,data_mb,storage_mb,index_mb`
- **Run both benchmarks on the same machine** before comparing numbers.

## Queries

| # | Name | Input | Output |
|---|---|---|---|
| Q1 | Full profile by username | random existing username | the whole profile: all fields, stats, privacy, interests, education, work, links |
| Q2 | Users in city with interest | random city + random interest | username, displayName, city; max 20 |
| Q3 | Users by company | random company (any job, current or past) | username, displayName, full work list; max 20 |
| Q4 | Top-5 interests in a country | random country | 5 × (interest, count), sorted by count desc |
| Q5 | Full-text search | one random word from `WORDS`, English stemming, displayName weighted 5× bio | username, displayName, score; top 20 by score |
| Q6 | Nearby users | centre of a random city, radius 10 km | username, city; the 20 nearest, sorted by distance |
| Q7 | Update profile | random existing username + random interest | add the interest if not present, `stats.posts += 1`, `updatedAt = now`; atomic |
| Q8 | Create profile | `make_profile(random.Random(SEED + size), size + k)` | inserted with all its parts; atomic |

## Known differences

- **Write durability:** PostgreSQL waits for the WAL flush on every commit. MongoDB's default write concern (`w: 1`) does not wait for the journal. Q7/Q8 compare the *default* settings; say so on the slide (or run Mongo with `j: true` for a like-for-like number).
- **Q6:** MongoDB uses a `2dsphere` index; plain PostgreSQL has no geo index (PostGIS would add one), so it uses a B-tree bounding box on latitude/longitude plus the haversine formula.
