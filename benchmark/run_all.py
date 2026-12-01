#!/usr/bin/env python3
"""Runs both benchmarks several times on this machine, then compare.py.

A single run can catch a background spike (other apps, OS tasks) on any query;
compare.py takes the median over the runs, which ignores such a run.

Usage (from the repo root, with `docker compose up -d` running):
    python benchmark/run_all.py          # 5 runs
    python benchmark/run_all.py 3        # 3 runs

Each run's CSVs are kept in results/runs/<n>/ (old runs are deleted first);
results/*.csv hold the last run. Takes about 5 minutes per run.
"""

import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS_DIR = ROOT / "results"
RUNS_DIR = RESULTS_DIR / "runs"
CSV_FILES = ["postgres_results.csv", "postgres_load.csv", "mongo_results.csv", "mongo_load.csv"]


def run(args, **kwargs):
    subprocess.run(args, cwd=ROOT, check=True, **kwargs)


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 5

    # the $jsonSchema validator, so bench_mongo.py benchmarks with validation
    with open(ROOT / "mongo" / "01_create_collection.js", "rb") as script:
        run(["docker", "exec", "-i", "sm_mongo", "mongosh", "social", "--quiet"],
            stdin=script, stdout=subprocess.DEVNULL)

    shutil.rmtree(RUNS_DIR, ignore_errors=True)
    t0 = time.perf_counter()
    for i in range(1, n + 1):
        print(f"\n######## run {i}/{n} ########", flush=True)
        # one database at a time, never both at once
        run([sys.executable, "benchmark/bench_mongo.py"])
        run([sys.executable, "benchmark/bench_postgres.py"])
        run_dir = RUNS_DIR / str(i)
        run_dir.mkdir(parents=True)
        for name in CSV_FILES:
            shutil.copy(RESULTS_DIR / name, run_dir / name)
    print(f"\n{n} runs in {(time.perf_counter() - t0) / 60:.1f} min", flush=True)

    run([sys.executable, "benchmark/compare.py"])


if __name__ == "__main__":
    main()
