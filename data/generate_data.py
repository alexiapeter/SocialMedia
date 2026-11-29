#!/usr/bin/env python3
"""Synthetic social media user profiles, shared by bench_postgres.py and bench_mongo.py.

A fixed seed gives exactly the same profiles on every run, so both databases
receive identical data. Profiles are nested dicts in the MongoDB document shape
(see mongo/01_create_collection.js); the SQL loader flattens them into 7 tables.

    from generate_data import generate_profiles
    profiles = generate_profiles(10_000)

    python data/generate_data.py 1000 > profiles_1000.jsonl    # optional export

Data:
  - 20 European cities in 12 countries, coordinates jittered by about 15 km
  - 1 to 8 interests out of 40, 0 to 3 schools, 0 to 4 jobs at 30 companies, 0 to 3 links
  - follower counts from a Pareto (long-tail) distribution
  - bio text built from a word list (for the full-text search)
"""

import json
import math
import random
import sys
from datetime import datetime, timedelta

SEED = 42

# (city, country, longitude, latitude)
CITIES = [
    ("Paris", "France", 2.3522, 48.8566),
    ("Lyon", "France", 4.8357, 45.7640),
    ("Marseille", "France", 5.3698, 43.2965),
    ("Berlin", "Germany", 13.4050, 52.5200),
    ("Munich", "Germany", 11.5820, 48.1351),
    ("Hamburg", "Germany", 9.9937, 53.5511),
    ("Madrid", "Spain", -3.7038, 40.4168),
    ("Barcelona", "Spain", 2.1734, 41.3851),
    ("Rome", "Italy", 12.4964, 41.9028),
    ("Milan", "Italy", 9.1900, 45.4642),
    ("Bucharest", "Romania", 26.1025, 44.4268),
    ("Cluj-Napoca", "Romania", 23.6236, 46.7712),
    ("London", "United Kingdom", -0.1276, 51.5072),
    ("Manchester", "United Kingdom", -2.2426, 53.4808),
    ("Amsterdam", "Netherlands", 4.9041, 52.3676),
    ("Vienna", "Austria", 16.3738, 48.2082),
    ("Warsaw", "Poland", 21.0122, 52.2297),
    ("Lisbon", "Portugal", -9.1393, 38.7223),
    ("Brussels", "Belgium", 4.3517, 50.8503),
    ("Stockholm", "Sweden", 18.0686, 59.3293),
]
COUNTRIES = sorted({c[1] for c in CITIES})

INTERESTS = [
    "music", "travel", "photography", "gaming", "football", "basketball", "tennis", "running",
    "cycling", "hiking", "climbing", "yoga", "fitness", "cooking", "baking", "coffee",
    "wine", "reading", "writing", "poetry", "movies", "series", "theatre", "art",
    "painting", "design", "fashion", "tech", "programming", "databases", "ai", "startups",
    "science", "history", "politics", "languages", "volunteering", "pets", "gardening", "chess",
]

COMPANIES = [
    "Acme Software", "Northwind", "Globex", "Initech", "Umbrella Labs", "Stark Digital",
    "Wayne Analytics", "Hooli", "Pied Piper", "Vandelay Industries", "Soylent Systems",
    "Cyberdyne", "Tyrell Data", "Wonka Foods", "Oceanic Air", "Massive Dynamic",
    "Aperture Science", "Black Mesa", "Blue Sun", "Gringotts Finance", "Monarch Media",
    "Nakatomi Trading", "Oscorp", "Prestige Worldwide", "Sterling Cooper", "Dunder Mifflin",
    "Bluth Company", "Krusty Retail", "Los Pollos", "Wernham Hogg",
]

TITLES = [
    "Software Engineer", "Backend Developer", "Frontend Developer", "Data Analyst",
    "Data Engineer", "Product Manager", "UX Designer", "QA Engineer", "DevOps Engineer",
    "Marketing Specialist", "Sales Manager", "Accountant", "Intern", "Team Lead",
]

SCHOOLS = [
    "University of Bucharest", "Politehnica University of Bucharest", "Babes-Bolyai University",
    "Sorbonne University", "Humboldt University", "Technical University of Munich",
    "Complutense University", "University of Barcelona", "Sapienza University",
    "Politecnico di Milano", "University College London", "University of Amsterdam",
    "University of Vienna", "University of Warsaw", "University of Lisbon", "KTH Stockholm",
]
DEGREES = ["BSc", "BA", "MSc", "MA", "MBA", "PhD"]

FIRST_NAMES = [
    "ana", "maria", "elena", "ioana", "sofia", "emma", "lea", "clara", "julia", "laura",
    "sara", "marta", "anna", "eva", "lucia", "andrei", "mihai", "alex", "david", "lucas",
    "paul", "luca", "marco", "jan", "tom", "leo", "noah", "adam", "victor", "daniel",
]
LAST_NAMES = [
    "popescu", "ionescu", "pop", "radu", "dumitru", "martin", "bernard", "dubois", "muller",
    "schmidt", "schneider", "garcia", "lopez", "martinez", "rossi", "russo", "ferrari",
    "smith", "jones", "brown", "dejong", "jansen", "novak", "kowalski", "nowak",
    "silva", "santos", "peeters", "andersson", "berg",
]

# content words only (no stop words, so every word is searchable with $text / tsvector)
WORDS = [
    "developer", "engineer", "designer", "student", "traveler", "photographer", "musician",
    "writer", "runner", "climber", "gamer", "foodie", "coffee", "mountains", "ocean", "city",
    "books", "movies", "music", "football", "startup", "data", "cloud", "code", "open",
    "source", "learning", "teaching", "family", "friends", "dogs", "cats", "nature",
    "weekend", "projects", "creative", "curious", "passionate", "building", "exploring",
    "cooking", "painting", "dancing", "science", "history", "languages", "europe",
    "adventure", "sunsets", "jazz", "rock", "classical", "football", "tennis", "chess",
    "volunteer", "mentor", "community", "design", "product",
]

LINK_KINDS = ["website", "github", "linkedin", "instagram", "x", "youtube"]
VISIBILITY = ["public", "followers", "private"]
WHO_CAN_MESSAGE = ["everyone", "followers", "nobody"]

BIRTH_START = datetime(1960, 1, 1)
BIRTH_SPAN_DAYS = (datetime(2008, 12, 31) - BIRTH_START).days
CREATED_START = datetime(2015, 1, 1)
CREATED_END = datetime(2026, 11, 1)
CREATED_SPAN_S = int((CREATED_END - CREATED_START).total_seconds())
CURRENT_YEAR = 2026

JITTER_DEG = 0.135  # about 15 km of latitude


def make_profile(rng: random.Random, i: int) -> dict:
    """One profile. `i` makes username and email unique."""
    first, last = rng.choice(FIRST_NAMES), rng.choice(LAST_NAMES)
    username = f"{first}.{last}{i}"
    city, country, lng, lat = rng.choice(CITIES)
    jitter_lat = rng.uniform(-JITTER_DEG, JITTER_DEG)
    jitter_lng = rng.uniform(-JITTER_DEG, JITTER_DEG) / math.cos(math.radians(lat))

    birth = BIRTH_START + timedelta(days=rng.randrange(BIRTH_SPAN_DAYS))
    created = CREATED_START + timedelta(seconds=rng.randrange(CREATED_SPAN_S))
    updated = created + timedelta(seconds=rng.randrange(int((CREATED_END - created).total_seconds()) + 1))

    education = []
    year = birth.year + 18
    for _ in range(rng.randint(0, 3)):
        if year > CURRENT_YEAR:
            break
        end = year + rng.randint(2, 5)
        education.append({
            "school": rng.choice(SCHOOLS),
            "degree": rng.choice(DEGREES),
            "startYear": year,
            "endYear": end if end <= CURRENT_YEAR else None,
        })
        year = end

    work = []
    year = birth.year + 21
    jobs = rng.randint(0, 4)
    for j in range(jobs):
        if year > CURRENT_YEAR:
            break
        end = year + rng.randint(1, 6)
        current = j == jobs - 1 and rng.random() < 0.7
        work.append({
            "company": rng.choice(COMPANIES),
            "title": rng.choice(TITLES),
            "startYear": year,
            "endYear": None if current or end > CURRENT_YEAR else end,
        })
        year = end

    links = [
        {"kind": kind, "url": f"https://{kind}.example.com/{username}"}
        for kind in rng.sample(LINK_KINDS, rng.randint(0, 3))
    ]

    bio_words = [rng.choice(WORDS) for _ in range(rng.randint(6, 18))]
    bio = " ".join(bio_words).capitalize() + "."

    return {
        "username": username,
        "email": f"{username}@example.com",
        "displayName": f"{first.capitalize()} {last.capitalize()}",
        "bio": bio,
        "birthDate": birth,
        "verified": rng.random() < 0.05,
        "location": {
            "city": city,
            "country": country,
            "geo": {"type": "Point", "coordinates": [round(lng + jitter_lng, 6), round(lat + jitter_lat, 6)]},
        },
        "interests": rng.sample(INTERESTS, rng.randint(1, 8)),
        "education": education,
        "work": work,
        "links": links,
        "privacy": {
            "visibility": rng.choice(VISIBILITY),
            "showEmail": rng.random() < 0.2,
            "showBirthDate": rng.random() < 0.5,
            "whoCanMessage": rng.choice(WHO_CAN_MESSAGE),
        },
        "stats": {
            "followers": int(min((rng.paretovariate(1.16) - 1) * 100, 5_000_000)),
            "following": int(min((rng.paretovariate(1.5) - 1) * 80, 7_500)),
            "posts": rng.randint(0, 500),
        },
        "createdAt": created,
        "updatedAt": updated,
    }


def generate_profiles(n: int, seed: int = SEED) -> list[dict]:
    """n profiles; the first k profiles are the same for every n >= k."""
    rng = random.Random(seed)
    return [make_profile(rng, i) for i in range(n)]


if __name__ == "__main__":
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 1000
    for profile in generate_profiles(count):
        print(json.dumps(profile, default=lambda o: o.isoformat()))
