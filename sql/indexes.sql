-- Secondary indexes, one per real query (see benchmark/QUERIES.md).
-- username and email are already indexed by their UNIQUE constraints.

-- Q2 users in a city with an interest
CREATE INDEX IF NOT EXISTS idx_users_city             ON users (city);
CREATE INDEX IF NOT EXISTS idx_user_interests_interest ON user_interests (interest_id);

-- Q4 top interests per country
CREATE INDEX IF NOT EXISTS idx_users_country          ON users (country);

-- Q3 users by company
CREATE INDEX IF NOT EXISTS idx_user_work_company      ON user_work (company);

-- Q1 profile page: foreign keys of the 1:N tables (PostgreSQL does not index FKs itself)
CREATE INDEX IF NOT EXISTS idx_user_work_user         ON user_work (user_id);
CREATE INDEX IF NOT EXISTS idx_user_education_user    ON user_education (user_id);
CREATE INDEX IF NOT EXISTS idx_user_links_user        ON user_links (user_id);

-- Q5 full-text search on the generated search_doc column (see schema.sql)
CREATE INDEX IF NOT EXISTS idx_users_fts ON users USING gin (search_doc);

-- Q6 nearby users: plain PostgreSQL has no geo index (PostGIS would add one),
-- so a B-tree on latitude narrows the bounding box before the haversine check.
CREATE INDEX IF NOT EXISTS idx_users_lat_lon          ON users (latitude, longitude);

ANALYZE;
