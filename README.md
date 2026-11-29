# SocialMedia

Document Storage: user profile for an online social media application.
SQL (PostgreSQL) vs NoSQL (MongoDB), benchmarked with 1,000 / 10,000 / 100,000 synthetic profiles. Docker based.

## Who does what

| Part | Owner |
|---|---|
| PostgreSQL (`sql/`, `benchmark/bench_postgres.py`) | Rares |
| MongoDB (`mongo/`, `benchmark/bench_mongo.py`, `cluster/`) | Alexia |
| Shared (`docker-compose.yml`, `requirements.txt`, `data/`, `benchmark/compare.py`, `presentation/`) | both, one author + one reviewer |

## Structure

```
data/          synthetic data generator (same seed for both databases)
sql/           PostgreSQL schema, indexes, queries Q1-Q8
mongo/         MongoDB collection + validation, indexes, queries Q1-Q8
benchmark/     one benchmark script per database + compare.py
cluster/       MongoDB replica set and sharding demos
results/       benchmark output (postgres_*.csv, mongo_*.csv)
presentation/  slides
```

## Results format

Both benchmark scripts write CSV with the same columns so `compare.py` can merge them:

```
size,db,query,mean_ms,p50_ms,p95_ms,runs
```
