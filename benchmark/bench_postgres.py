#!/usr/bin/env python3
"""PostgreSQL benchmark: loads 1K / 10K / 100K synthetic profiles and times Q1-Q8.

Mirrors bench_mongo.py: same generator and seed, same query parameters, same
run counts and the same output columns.

Usage (from the repo root, with `docker compose up -d` running):
    python benchmark/bench_postgres.py               # 1000 10000 100000
    python benchmark/bench_postgres.py 1000 10000    # selected sizes only
    RUNS=500 python benchmark/bench_postgres.py      # more repetitions

Environment: PGHOST/PGPORT/PGUSER/PGPASSWORD/PGDATABASE (default
localhost:5433, social/social/social), RUNS (200), HEAVY_RUNS (30, for the
aggregation Q4), WARMUP (5).

For each size: recreate the schema (sql/schema.sql), bulk load with COPY, build the
indexes (sql/indexes.sql), measure storage, save EXPLAIN ANALYZE plans, then
time each query with random parameters. Timed queries run as prepared statements
(psycopg 3, prepare=True): planned once, so the timings measure execution.
WARNING: this drops all tables; after the run they hold the largest data set.

Output (same columns as bench_mongo.py, so compare.py can merge them):
    results/postgres_results.csv    size,db,query,mean_ms,p50_ms,p95_ms,runs
    results/postgres_load.csv       size,db,docs,load_s,index_s,data_mb,storage_mb,index_mb
    results/postgres_explain_<size>.txt
"""

import csv
import io
import json
import math
import os
import random
import statistics
import sys
import time
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "data"))
from generate_data import (  # noqa: E402
    CITIES, COMPANIES, COUNTRIES, INTERESTS, SEED, WORDS, generate_profiles, make_profile,
)

PG = dict(
    host=os.environ.get("PGHOST", "localhost"),
    port=int(os.environ.get("PGPORT", 5433)),  # sm_postgres, see docker-compose.yml
    user=os.environ.get("PGUSER", "social"),
    password=os.environ.get("PGPASSWORD", "social"),
    dbname=os.environ.get("PGDATABASE", "social"),
)
RUNS = int(os.environ.get("RUNS", 200))
HEAVY_RUNS = int(os.environ.get("HEAVY_RUNS", 30))
WARMUP = int(os.environ.get("WARMUP", 5))
DEFAULT_SIZES = [1_000, 10_000, 100_000]
RESULTS_DIR = ROOT / "results"

TABLES = ["users", "user_stats", "privacy_settings", "interests",
          "user_interests", "user_education", "user_work", "user_links"]


# ---------------------------------------------------------------------------
# Queries Q1-Q8 (same as sql/queries.sql, with parameters)
# ---------------------------------------------------------------------------
SQL_PROFILE = """
SELECT u.user_id, u.username, u.email, u.display_name, u.bio, u.birth_date,
       u.city, u.country, u.latitude, u.longitude, u.verified,
       u.created_at, u.updated_at,
       json_build_object('followers', s.followers, 'following', s.following,
                         'posts', s.posts) AS stats,
       json_build_object('visibility', p.visibility, 'showEmail', p.show_email,
                         'showBirthDate', p.show_birth_date,
                         'whoCanMessage', p.who_can_message) AS privacy,
       (SELECT coalesce(json_agg(i.name ORDER BY i.name), '[]')
          FROM user_interests ui JOIN interests i ON i.interest_id = ui.interest_id
         WHERE ui.user_id = u.user_id) AS interests,
       (SELECT coalesce(json_agg(json_build_object('school', e.school, 'degree', e.degree,
                                 'startYear', e.start_year, 'endYear', e.end_year)
                                 ORDER BY e.start_year), '[]')
          FROM user_education e WHERE e.user_id = u.user_id) AS education,
       (SELECT coalesce(json_agg(json_build_object('company', w.company, 'title', w.title,
                                 'startYear', w.start_year, 'endYear', w.end_year)
                                 ORDER BY w.start_year), '[]')
          FROM user_work w WHERE w.user_id = u.user_id) AS work,
       (SELECT coalesce(json_agg(json_build_object('kind', l.kind, 'url', l.url)), '[]')
          FROM user_links l WHERE l.user_id = u.user_id) AS links
  FROM users u
  JOIN user_stats s       ON s.user_id = u.user_id
  JOIN privacy_settings p ON p.user_id = u.user_id
 WHERE u.username = %s
"""

SQL_CITY_INTEREST = """
SELECT u.username, u.display_name, u.city
  FROM users u
  JOIN user_interests ui ON ui.user_id = u.user_id
  JOIN interests i       ON i.interest_id = ui.interest_id
 WHERE u.city = %s AND i.name = %s
 LIMIT 20
"""

# like the MongoDB projection {username, displayName, work}: the whole work list
SQL_COMPANY = """
SELECT u.username, u.display_name,
       (SELECT json_agg(json_build_object('company', w2.company, 'title', w2.title,
                        'startYear', w2.start_year, 'endYear', w2.end_year)
                        ORDER BY w2.start_year)
          FROM user_work w2 WHERE w2.user_id = u.user_id) AS work
  FROM users u
 WHERE u.user_id IN (SELECT user_id FROM user_work WHERE company = %s)
 LIMIT 20
"""

SQL_TOP_INTERESTS = """
SELECT i.name, count(*) AS users
  FROM users u
  JOIN user_interests ui ON ui.user_id = u.user_id
  JOIN interests i       ON i.interest_id = ui.interest_id
 WHERE u.country = %s
 GROUP BY i.name
 ORDER BY users DESC
 LIMIT 5
"""

# ranked like $text + sort by textScore; weights {D, C, B, A}: name 5x bio
SQL_TEXT = """
SELECT username, display_name,
       ts_rank('{0.2, 0.2, 0.2, 1.0}', search_doc, q) AS score
  FROM users, plainto_tsquery('english', %s) AS q
 WHERE search_doc @@ q
 ORDER BY score DESC
 LIMIT 20
"""

# bounding box (idx_users_lat_lon), then exact haversine distance, nearest first
SQL_NEARBY = """
SELECT username, city, dist_km
  FROM (SELECT username, city,
               6371 * 2 * asin(sqrt(
                   power(sin(radians(latitude - %(lat)s) / 2), 2) +
                   cos(radians(%(lat)s)) * cos(radians(latitude)) *
                   power(sin(radians(longitude - %(lng)s) / 2), 2))) AS dist_km
          FROM users
         WHERE latitude  BETWEEN %(lat_min)s AND %(lat_max)s
           AND longitude BETWEEN %(lng_min)s AND %(lng_max)s) AS box
 WHERE dist_km <= %(radius)s
 ORDER BY dist_km
 LIMIT 20
"""


def nearby_params(lng, lat, radius_km=10.0):
    dlat = radius_km / 111.0
    dlng = dlat / math.cos(math.radians(lat))
    return dict(lat=lat, lng=lng, radius=radius_km,
                lat_min=lat - dlat, lat_max=lat + dlat,
                lng_min=lng - dlng, lng_max=lng + dlng)


# ---------------------------------------------------------------------------
# Document -> rows
# ---------------------------------------------------------------------------
def user_row(uid, d):
    lng, lat = d["location"]["geo"]["coordinates"]
    return (uid, d["username"], d["email"], d["displayName"], d["bio"],
            d["birthDate"].date(), d["location"]["city"], d["location"]["country"],
            lat, lng, d["verified"], d["createdAt"], d["updatedAt"])


def stats_row(uid, d):
    s = d["stats"]
    return (uid, s["followers"], s["following"], s["posts"])


def privacy_row(uid, d):
    p = d["privacy"]
    return (uid, p["visibility"], p["showEmail"], p["showBirthDate"], p["whoCanMessage"])


def child_rows(uid, d, interest_ids):
    interests = [(uid, interest_ids[name]) for name in d["interests"]]
    education = [(uid, e["school"], e["degree"], e["startYear"], e["endYear"])
                 for e in d["education"]]
    work = [(uid, w["company"], w["title"], w["startYear"], w["endYear"])
            for w in d["work"]]
    links = [(uid, l["kind"], l["url"]) for l in d["links"]]
    return interests, education, work, links


COPY_COLUMNS = {
    "users": "user_id, username, email, display_name, bio, birth_date, city, country, "
             "latitude, longitude, verified, created_at, updated_at",
    "user_stats": "user_id, followers, following, posts",
    "privacy_settings": "user_id, visibility, show_email, show_birth_date, who_can_message",
    "user_interests": "user_id, interest_id",
    "user_education": "user_id, school, degree, start_year, end_year",
    "user_work": "user_id, company, title, start_year, end_year",
    "user_links": "user_id, kind, url",
}
COPY_ESCAPES = str.maketrans({"\\": "\\\\", "\t": "\\t", "\n": "\\n", "\r": "\\r"})


def copy_value(v):
    """One value in COPY text format."""
    if v is None:
        return "\\N"
    if isinstance(v, bool):
        return "t" if v else "f"
    return str(v).translate(COPY_ESCAPES)


def copy_rows(cur, table, rows):
    buf = io.StringIO()
    for row in rows:
        buf.write("\t".join(copy_value(v) for v in row))
        buf.write("\n")
    with cur.copy(f"COPY {table} ({COPY_COLUMNS[table]}) FROM STDIN") as copy:
        copy.write(buf.getvalue())


# ---------------------------------------------------------------------------
# Setup, load, storage
# ---------------------------------------------------------------------------
def reset_schema(conn):
    """Recreate the 8 tables and fill the interests lookup; returns {name: id}."""
    with conn.cursor() as cur:
        cur.execute((ROOT / "sql" / "schema.sql").read_text(encoding="utf-8"))
        cur.executemany("INSERT INTO interests (name) VALUES (%s)", [(n,) for n in INTERESTS])
        cur.execute("SELECT name, interest_id FROM interests")
        return dict(cur.fetchall())


def bulk_load(conn, profiles, interest_ids):
    t0 = time.perf_counter()
    rows = {t: [] for t in COPY_COLUMNS}
    for uid, d in enumerate(profiles, start=1):
        rows["users"].append(user_row(uid, d))
        rows["user_stats"].append(stats_row(uid, d))
        rows["privacy_settings"].append(privacy_row(uid, d))
        i, e, w, l = child_rows(uid, d, interest_ids)
        rows["user_interests"] += i
        rows["user_education"] += e
        rows["user_work"] += w
        rows["user_links"] += l

    with conn.cursor() as cur:
        for table in COPY_COLUMNS:  # parents first, so the foreign keys hold
            copy_rows(cur, table, rows[table])
        cur.execute("SELECT setval('users_user_id_seq', (SELECT max(user_id) FROM users))")
    return time.perf_counter() - t0, sum(len(r) for r in rows.values()) + len(interest_ids)


def build_indexes(conn):
    t0 = time.perf_counter()
    with conn.cursor() as cur:
        cur.execute((ROOT / "sql" / "indexes.sql").read_text(encoding="utf-8"))
    return time.perf_counter() - t0


def storage_mb(conn):
    """(data_mb, storage_mb, index_mb). PostgreSQL does not compress rows, so data = storage."""
    with conn.cursor() as cur:
        cur.execute("VACUUM ANALYZE")
        # flush the freshly loaded data to disk now, so the background
        # checkpoint does not overlap the timed queries (like fsync in bench_mongo.py)
        cur.execute("CHECKPOINT")
        cur.execute("SELECT sum(pg_table_size(t::regclass)), sum(pg_indexes_size(t::regclass)) "
                    "FROM unnest(%s::text[]) AS t", (TABLES,))
        table_b, index_b = (float(v) for v in cur.fetchone())

    def mb(b):
        return round(b / 1024 / 1024, 2)

    return mb(table_b), mb(table_b), mb(index_b)


# ---------------------------------------------------------------------------
# Writes
# ---------------------------------------------------------------------------
# One statement each, so a write is one round trip (like updateOne / insertOne).
# A single statement is atomic on its own: all its CTEs commit or none do.
SQL_UPDATE = """
WITH u AS (SELECT user_id FROM users WHERE username = %(username)s),
     add_interest AS (
         INSERT INTO user_interests (user_id, interest_id)
         SELECT u.user_id, i.interest_id FROM u JOIN interests i ON i.name = %(interest)s
         ON CONFLICT DO NOTHING),
     bump_posts AS (
         UPDATE user_stats s SET posts = s.posts + 1 FROM u WHERE s.user_id = u.user_id)
UPDATE users SET updated_at = now() FROM u WHERE users.user_id = u.user_id
"""

SQL_INSERT = """
WITH u AS (
         INSERT INTO users (username, email, display_name, bio, birth_date, city, country,
                            latitude, longitude, verified, created_at, updated_at)
         VALUES (%(username)s, %(email)s, %(display_name)s, %(bio)s, %(birth_date)s,
                 %(city)s, %(country)s, %(lat)s, %(lng)s, %(verified)s,
                 %(created_at)s, %(updated_at)s)
         RETURNING user_id),
     s AS (
         INSERT INTO user_stats (user_id, followers, following, posts)
         SELECT user_id, %(followers)s, %(following)s, %(posts)s FROM u),
     p AS (
         INSERT INTO privacy_settings (user_id, visibility, show_email, show_birth_date,
                                       who_can_message)
         SELECT user_id, %(visibility)s, %(show_email)s, %(show_birth_date)s,
                %(who_can_message)s FROM u),
     i AS (
         INSERT INTO user_interests (user_id, interest_id)
         SELECT u.user_id, i.interest_id
           FROM u JOIN interests i ON i.name = ANY(%(interests)s::text[])),
     e AS (
         INSERT INTO user_education (user_id, school, degree, start_year, end_year)
         SELECT u.user_id, x.school, x.degree, x."startYear", x."endYear"
           FROM u, jsonb_to_recordset(%(education)s::jsonb)
                AS x(school text, degree text, "startYear" int, "endYear" int)),
     w AS (
         INSERT INTO user_work (user_id, company, title, start_year, end_year)
         SELECT u.user_id, x.company, x.title, x."startYear", x."endYear"
           FROM u, jsonb_to_recordset(%(work)s::jsonb)
                AS x(company text, title text, "startYear" int, "endYear" int))
INSERT INTO user_links (user_id, kind, url)
SELECT u.user_id, x.kind, x.url
  FROM u, jsonb_to_recordset(%(links)s::jsonb) AS x(kind text, url text)
"""


def insert_params(d):
    """Q8 parameters: scalar fields as values, the lists as JSON / an array."""
    lng, lat = d["location"]["geo"]["coordinates"]
    s, p = d["stats"], d["privacy"]
    return dict(
        username=d["username"], email=d["email"], display_name=d["displayName"],
        bio=d["bio"], birth_date=d["birthDate"].date(), city=d["location"]["city"],
        country=d["location"]["country"], lat=lat, lng=lng, verified=d["verified"],
        created_at=d["createdAt"], updated_at=d["updatedAt"],
        followers=s["followers"], following=s["following"], posts=s["posts"],
        visibility=p["visibility"], show_email=p["showEmail"],
        show_birth_date=p["showBirthDate"], who_can_message=p["whoCanMessage"],
        interests=d["interests"], education=json.dumps(d["education"]),
        work=json.dumps(d["work"]), links=json.dumps(d["links"]),
    )


# ---------------------------------------------------------------------------
# Queries with random parameters (same draws as bench_mongo.py)
# ---------------------------------------------------------------------------
def make_queries(cur, usernames, size):
    city_names = [c[0] for c in CITIES]
    # Q8 inserts new profiles; generated up front so generation is not timed
    new_rng = random.Random(SEED + size)
    new_profiles = iter([make_profile(new_rng, size + k) for k in range(WARMUP + RUNS)])

    # prepare=True: each query is parsed and planned once (server-side prepared
    # statement) and the plan is reused on every later run, like MongoDB's plan cache
    def fetch(sql, params):
        cur.execute(sql, params, prepare=True)
        return cur.fetchall()

    def q1(r):
        return fetch(SQL_PROFILE, (r.choice(usernames),))

    def q2(r):
        return fetch(SQL_CITY_INTEREST, (r.choice(city_names), r.choice(INTERESTS)))

    def q3(r):
        return fetch(SQL_COMPANY, (r.choice(COMPANIES),))

    def q4(r):
        return fetch(SQL_TOP_INTERESTS, (r.choice(COUNTRIES),))

    def q5(r):
        return fetch(SQL_TEXT, (r.choice(WORDS),))

    def q6(r):
        _, _, lng, lat = r.choice(CITIES)
        return fetch(SQL_NEARBY, nearby_params(lng, lat))

    def q7(r):
        cur.execute(SQL_UPDATE, dict(username=r.choice(usernames), interest=r.choice(INTERESTS)),
                    prepare=True)

    def q8(_r):
        cur.execute(SQL_INSERT, insert_params(next(new_profiles)), prepare=True)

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


def save_explains(conn, size, usernames):
    """EXPLAIN ANALYZE of the main read queries, as material for the slides."""
    _, _, lng, lat = next(c for c in CITIES if c[0] == "Paris")
    plans = [
        ("Q1 Full profile by username", SQL_PROFILE, (usernames[42 % len(usernames)],)),
        ("Q2 Users in city with interest", SQL_CITY_INTEREST, ("Paris", "photography")),
        ("Q4 Top-5 interests per country", SQL_TOP_INTERESTS, ("Romania",)),
        ("Q5 Full-text search", SQL_TEXT, ("photographer",)),
        ("Q6 Nearby users (10 km)", SQL_NEARBY, nearby_params(lng, lat)),
    ]
    out = []
    # client-side binding: the plans are shown with the literal values filled in
    with psycopg.ClientCursor(conn) as cur:
        for name, sql, params in plans:
            cur.execute("EXPLAIN (ANALYZE, BUFFERS) " + sql, params)
            out.append(f"===== {name} ({size:,} profiles) =====")
            out += [r[0] for r in cur.fetchall()]
            out.append("")
    (RESULTS_DIR / f"postgres_explain_{size}.txt").write_text("\n".join(out), encoding="utf-8")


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
    # autocommit: every statement is its own transaction
    conn = psycopg.connect(connect_timeout=5, autocommit=True, **PG)
    with conn.cursor() as cur:
        cur.execute("SHOW server_version")
        version = cur.fetchone()[0]
    print(f"PostgreSQL {version} at {PG['host']}:{PG['port']}, sizes {sizes}, "
          f"runs {RUNS} (heavy {HEAVY_RUNS}), warm-up {WARMUP}")
    RESULTS_DIR.mkdir(exist_ok=True)

    query_rows, load_rows = [], []
    for size in sizes:
        print(f"\n=== {size:,} profiles ===")
        t0 = time.perf_counter()
        profiles = generate_profiles(size)
        usernames = [p["username"] for p in profiles]
        print(f"  generated in {time.perf_counter() - t0:.2f} s")

        interest_ids = reset_schema(conn)
        load_s, rows_total = bulk_load(conn, profiles, interest_ids)
        index_s = build_indexes(conn)
        data_mb, store_mb, index_mb = storage_mb(conn)
        print(f"  bulk load {load_s:.2f} s ({rows_total:,} rows in 8 tables), "
              f"indexes {index_s:.2f} s, data {data_mb} MB, storage {store_mb} MB, "
              f"indexes {index_mb} MB")
        load_rows.append({
            "size": size, "db": "postgresql", "docs": size,
            "load_s": round(load_s, 3), "index_s": round(index_s, 3),
            "data_mb": data_mb, "storage_mb": store_mb, "index_mb": index_mb,
        })

        save_explains(conn, size, usernames)

        rng = random.Random(SEED)
        with conn.cursor() as cur:
            for qid, desc, fn, heavy in make_queries(cur, usernames, size):
                stats = time_query(fn, HEAVY_RUNS if heavy else RUNS, rng)
                print(f"  {qid} {desc:<30} mean {stats['mean_ms']:>8.3f}  "
                      f"p50 {stats['p50_ms']:>8.3f}  p95 {stats['p95_ms']:>8.3f} ms  "
                      f"({stats['runs']} runs)")
                query_rows.append({"size": size, "db": "postgresql", "query": qid, **stats})

    conn.close()
    write_csv(RESULTS_DIR / "postgres_results.csv",
              ["size", "db", "query", "mean_ms", "p50_ms", "p95_ms", "runs"], query_rows)
    write_csv(RESULTS_DIR / "postgres_load.csv",
              ["size", "db", "docs", "load_s", "index_s", "data_mb", "storage_mb", "index_mb"],
              load_rows)
    print(f"\nwrote {RESULTS_DIR / 'postgres_results.csv'} and {RESULTS_DIR / 'postgres_load.csv'}")


if __name__ == "__main__":
    main()
