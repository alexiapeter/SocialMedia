-- Relational model of a social media user profile (8 tables, normalized).
-- Two deliberate exceptions to 3NF: country depends on city (kept in users so
-- Q4 needs no extra join), and search_doc is derived from display_name + bio.
-- Secondary indexes are in indexes.sql; the benchmark creates them after the
-- bulk load, which is faster than maintaining them row by row.
--
--   docker exec -i sm_postgres psql -U social -f /sql/schema.sql

DROP TABLE IF EXISTS user_links, user_work, user_education, user_interests,
                     interests, privacy_settings, user_stats, users CASCADE;

-- Main entity
CREATE TABLE users (
    user_id       BIGSERIAL PRIMARY KEY,
    username      VARCHAR(30)  NOT NULL UNIQUE,
    email         VARCHAR(120) NOT NULL UNIQUE,
    display_name  VARCHAR(80)  NOT NULL,
    bio           TEXT,
    birth_date    DATE,
    city          VARCHAR(60),
    country       VARCHAR(60),
    latitude      DOUBLE PRECISION,
    longitude     DOUBLE PRECISION,
    verified      BOOLEAN      NOT NULL DEFAULT FALSE,
    created_at    TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ  NOT NULL DEFAULT now(),
    -- full-text document for Q5: name (weight A) + bio (weight D), English stemming,
    -- kept up to date by PostgreSQL on every INSERT/UPDATE
    search_doc    TSVECTOR GENERATED ALWAYS AS (
                      setweight(to_tsvector('english', display_name), 'A') ||
                      setweight(to_tsvector('english', coalesce(bio, '')), 'D')) STORED
);

-- 1:1, kept apart because the counters change much more often than the profile
CREATE TABLE user_stats (
    user_id    BIGINT PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
    followers  INTEGER NOT NULL DEFAULT 0,
    following  INTEGER NOT NULL DEFAULT 0,
    posts      INTEGER NOT NULL DEFAULT 0
);

-- 1:1
CREATE TABLE privacy_settings (
    user_id          BIGINT PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
    visibility       VARCHAR(10) NOT NULL DEFAULT 'public'
                     CHECK (visibility IN ('public', 'followers', 'private')),
    show_email       BOOLEAN NOT NULL DEFAULT FALSE,
    show_birth_date  BOOLEAN NOT NULL DEFAULT FALSE,
    who_can_message  VARCHAR(10) NOT NULL DEFAULT 'everyone'
                     CHECK (who_can_message IN ('everyone', 'followers', 'nobody'))
);

-- Lookup
CREATE TABLE interests (
    interest_id  SERIAL PRIMARY KEY,
    name         VARCHAR(40) NOT NULL UNIQUE
);

-- M:N
CREATE TABLE user_interests (
    user_id      BIGINT  NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    interest_id  INTEGER NOT NULL REFERENCES interests(interest_id),
    PRIMARY KEY (user_id, interest_id)
);

-- 1:N
CREATE TABLE user_education (
    education_id  BIGSERIAL PRIMARY KEY,
    user_id       BIGINT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    school        VARCHAR(120) NOT NULL,
    degree        VARCHAR(60),
    start_year    SMALLINT,
    end_year      SMALLINT
);

-- 1:N
CREATE TABLE user_work (
    work_id     BIGSERIAL PRIMARY KEY,
    user_id     BIGINT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    company     VARCHAR(120) NOT NULL,
    title       VARCHAR(80),
    start_year  SMALLINT,
    end_year    SMALLINT          -- NULL = current job
);

-- 1:N
CREATE TABLE user_links (
    link_id  BIGSERIAL PRIMARY KEY,
    user_id  BIGINT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    kind     VARCHAR(20)  NOT NULL,
    url      VARCHAR(255) NOT NULL
);
