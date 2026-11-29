-- Q1-Q8 on PostgreSQL with fixed example values, for the live demo.
-- Needs data loaded first (python benchmark/bench_postgres.py leaves the
-- largest size in the database).
--
--   docker exec -it sm_postgres psql -U social -f /sql/queries.sql

\timing on
\pset pager off

\echo '=== Q1 full profile by username (8 tables) ==='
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
 WHERE u.username = 'lea.brown42' \gx

\echo '=== Q2 users in a city with an interest ==='
SELECT u.username, u.display_name, u.city
  FROM users u
  JOIN user_interests ui ON ui.user_id = u.user_id
  JOIN interests i       ON i.interest_id = ui.interest_id
 WHERE u.city = 'Paris' AND i.name = 'photography'
 LIMIT 20;

EXPLAIN (ANALYZE, BUFFERS, COSTS OFF)
SELECT u.username, u.display_name, u.city
  FROM users u
  JOIN user_interests ui ON ui.user_id = u.user_id
  JOIN interests i       ON i.interest_id = ui.interest_id
 WHERE u.city = 'Paris' AND i.name = 'photography'
 LIMIT 20;

\echo '=== Q3 users by company ==='
SELECT u.username, u.display_name,
       (SELECT json_agg(json_build_object('company', w2.company, 'title', w2.title,
                        'startYear', w2.start_year, 'endYear', w2.end_year)
                        ORDER BY w2.start_year)
          FROM user_work w2 WHERE w2.user_id = u.user_id) AS work
  FROM users u
 WHERE u.user_id IN (SELECT user_id FROM user_work WHERE company = 'Globex')
 LIMIT 20;

\echo '=== Q4 top-5 interests in a country ==='
SELECT i.name AS interest, count(*) AS users
  FROM users u
  JOIN user_interests ui ON ui.user_id = u.user_id
  JOIN interests i       ON i.interest_id = ui.interest_id
 WHERE u.country = 'Romania'
 GROUP BY i.name
 ORDER BY users DESC
 LIMIT 5;

\echo '=== Q5 full-text search, ranked (name weighs 5x bio) ==='
SELECT username, display_name,
       round(ts_rank('{0.2, 0.2, 0.2, 1.0}', search_doc, q)::numeric, 3) AS score
  FROM users, plainto_tsquery('english', 'photographer') AS q
 WHERE search_doc @@ q
 ORDER BY score DESC
 LIMIT 20;

\echo '=== Q6 20 nearest users within 10 km of central Paris ==='
-- bounding box (uses idx_users_lat_lon), then exact haversine distance
SELECT username, city, round(dist_km::numeric, 2) AS dist_km
  FROM (SELECT username, city,
               6371 * 2 * asin(sqrt(
                   power(sin(radians(latitude - 48.8566) / 2), 2) +
                   cos(radians(48.8566)) * cos(radians(latitude)) *
                   power(sin(radians(longitude - 2.3522) / 2), 2))) AS dist_km
          FROM users
         WHERE latitude  BETWEEN 48.8566 - 0.0901 AND 48.8566 + 0.0901
           AND longitude BETWEEN 2.3522 - 0.1370 AND 2.3522 + 0.1370) AS box
 WHERE dist_km <= 10
 ORDER BY dist_km
 LIMIT 20;

\echo '=== Q7 update: add interest, posts + 1, updated_at (one atomic statement, 3 tables) ==='
WITH u AS (SELECT user_id FROM users WHERE username = 'lea.brown42'),
     add_interest AS (
         INSERT INTO user_interests (user_id, interest_id)
         SELECT u.user_id, i.interest_id FROM u JOIN interests i ON i.name = 'chess'
         ON CONFLICT DO NOTHING),
     bump_posts AS (
         UPDATE user_stats s SET posts = s.posts + 1 FROM u WHERE s.user_id = u.user_id)
UPDATE users SET updated_at = now() FROM u WHERE users.user_id = u.user_id;

\echo '=== Q8 create a profile: one atomic statement over 7 tables ==='
BEGIN;
WITH u AS (
    INSERT INTO users (username, email, display_name, bio, birth_date, city,
                       country, latitude, longitude)
    VALUES ('demo_user', 'demo_user@mail.example.com', 'Demo User',
            'curious learner based in Paris', '2000-05-01', 'Paris', 'France',
            48.85, 2.35)
    ON CONFLICT (username) DO NOTHING
    RETURNING user_id
), s AS (
    INSERT INTO user_stats (user_id) SELECT user_id FROM u
), p AS (
    INSERT INTO privacy_settings (user_id) SELECT user_id FROM u
), i AS (
    INSERT INTO user_interests (user_id, interest_id)
    SELECT u.user_id, interests.interest_id FROM u, interests
     WHERE interests.name IN ('chess', 'coffee')
), e AS (
    INSERT INTO user_education (user_id, school, degree, start_year, end_year)
    SELECT user_id, 'Sorbonne University', 'MSc', 2022, 2024 FROM u
), w AS (
    INSERT INTO user_work (user_id, company, title, start_year)
    SELECT user_id, 'Globex', 'Data Engineer', 2024 FROM u
)
INSERT INTO user_links (user_id, kind, url)
SELECT user_id, 'github', 'https://github.example.com/demo_user' FROM u;
COMMIT;

\echo '=== Storage per table ==='
SELECT relname AS table_name,
       pg_size_pretty(pg_total_relation_size(relid)) AS total_size,
       n_live_tup AS rows
  FROM pg_stat_user_tables
 ORDER BY pg_total_relation_size(relid) DESC;
