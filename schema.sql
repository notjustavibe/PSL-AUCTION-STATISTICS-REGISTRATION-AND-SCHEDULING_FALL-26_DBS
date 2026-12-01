-- =====================================================================
--  PSL 2027 Draft & Auction System  --  SQLite schema
--
--  Money is stored as INTEGER LAKH PKR (1 crore = 100 lakh) to avoid
--  floating point errors.  100 crore budget = 10,000 lakh.
--
--  Layout of this file
--    1. configuration      rules, tier_rules, rating_criteria
--    2. teams & accounts
--    3. players            + rename history
--    4. match data         matches, match_players, batting_innings, bowling_innings
--    5. career stats       player_stats (computed from 4 by SQL), player_seasons
--    6. ratings & tiers    views that score every criterion, player_rating table
--    7. draft              squad, lots, bids, lot_passes
--    8. views              player card, available players, team summary ...
--    9. triggers           the rule book, enforced by the database itself
-- =====================================================================
PRAGMA foreign_keys = ON;

-- =====================================================================
-- 1. CONFIGURATION
-- =====================================================================
CREATE TABLE rules (
    key         TEXT PRIMARY KEY,
    value       INTEGER NOT NULL,
    description TEXT NOT NULL
);

-- Tiers are given by RANK: the best `top_n` rated players (cumulative) are in that tier.
-- Platinum top 24 = exactly 8 teams x 3, so the 3-Platinum cap genuinely bites.
-- The last tier (Emerging) has top_n NULL = everybody else.
CREATE TABLE tier_rules (
    tier                 TEXT PRIMARY KEY,
    rank                 INTEGER NOT NULL UNIQUE,      -- 1 = best, checked in this order
    top_n                INTEGER CHECK (top_n IS NULL OR top_n > 0),
    min_rating           REAL    NOT NULL DEFAULT 0,   -- optional floor on the rating as well
    -- second route into a tier: a T20-career rating (from t20_career_stats) of at least this.
    -- NULL = no T20 route into this tier.  A player gets the BETTER of the two routes.
    min_t20_rating       REAL CHECK (min_t20_rating IS NULL OR min_t20_rating BETWEEN 0 AND 130),
    base_price_lakh      INTEGER NOT NULL CHECK (base_price_lakh > 0),
    retention_price_lakh INTEGER NOT NULL CHECK (retention_price_lakh > 0)
);

-- How a player is rated. One row per criterion. A criterion gives 0..weight points:
--   points = weight * clamp((value - poor) / (excellent - poor), 0, 1)
-- For "lower is better" stats (economy, bowling average) simply set excellent < poor.
-- Rate stats (strike rate, averages, economy) only count once the player has faced /
-- bowled `min_balls` balls, so a 2-match wonder cannot top the table.
CREATE TABLE rating_criteria (
    criterion  TEXT PRIMARY KEY,
    scale      TEXT NOT NULL CHECK (scale IN ('batting', 'bowling')),
    label      TEXT NOT NULL,
    weight     REAL NOT NULL CHECK (weight >= 0),
    poor       REAL NOT NULL,
    excellent  REAL NOT NULL CHECK (excellent <> poor),
    min_balls  INTEGER NOT NULL DEFAULT 0,
    sort_order INTEGER NOT NULL DEFAULT 0,
    -- the same criterion scored against a whole T20 CAREER (internationals + every league),
    -- which is far bigger than a PSL record, so it needs its own poor / excellent marks
    ext_poor      REAL    NOT NULL,
    ext_excellent REAL    NOT NULL,
    ext_min_balls INTEGER NOT NULL DEFAULT 0,
    CHECK (ext_excellent <> ext_poor)
);

-- who is performing the current change (used by the history triggers)
CREATE TABLE app_context (key TEXT PRIMARY KEY, value TEXT NOT NULL);
INSERT INTO app_context VALUES ('actor', 'system');

-- =====================================================================
-- 2. TEAMS & ACCOUNTS
-- =====================================================================
CREATE TABLE teams (
    team_id               INTEGER PRIMARY KEY,
    name                  TEXT NOT NULL UNIQUE COLLATE NOCASE CHECK (length(trim(name)) > 0),
    short_code            TEXT NOT NULL UNIQUE,
    budget_remaining_lakh INTEGER NOT NULL CHECK (budget_remaining_lakh >= 0)
);

CREATE TABLE team_name_history (
    history_id INTEGER PRIMARY KEY AUTOINCREMENT,
    team_id    INTEGER NOT NULL REFERENCES teams(team_id),
    old_name   TEXT NOT NULL,
    new_name   TEXT NOT NULL,
    changed_by TEXT NOT NULL,
    changed_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TRIGGER trg_team_rename AFTER UPDATE OF name ON teams
WHEN OLD.name <> NEW.name
BEGIN
    INSERT INTO team_name_history (team_id, old_name, new_name, changed_by)
    VALUES (OLD.team_id, OLD.name, NEW.name,
            (SELECT value FROM app_context WHERE key = 'actor'));
END;

CREATE TABLE accounts (
    account_id INTEGER PRIMARY KEY,
    username   TEXT NOT NULL UNIQUE,
    role       TEXT NOT NULL CHECK (role IN ('admin', 'team')),
    team_id    INTEGER UNIQUE REFERENCES teams(team_id),
    salt       BLOB NOT NULL,
    pw_hash    BLOB NOT NULL,
    CHECK ((role = 'admin' AND team_id IS NULL) OR (role = 'team' AND team_id IS NOT NULL))
);

-- =====================================================================
-- 3. PLAYERS
-- =====================================================================
CREATE TABLE players (
    player_id          INTEGER PRIMARY KEY,
    source_id          TEXT UNIQUE,                    -- Cricsheet id (NULL for new entries)
    name               TEXT NOT NULL CHECK (length(trim(name)) > 0),
    is_new_entry       INTEGER NOT NULL DEFAULT 0 CHECK (is_new_entry IN (0, 1)),
    role               TEXT CHECK (role IN ('Batter','Bowler','All-rounder','Wicketkeeper')),
    batting_style      TEXT CHECK (batting_style IN ('Right-hand','Left-hand')),
    bowling_style      TEXT,
    birth_year         INTEGER,
    city               TEXT,
    registered_by_team INTEGER REFERENCES teams(team_id),
    created_at         TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE player_name_history (
    history_id INTEGER PRIMARY KEY AUTOINCREMENT,
    player_id  INTEGER NOT NULL REFERENCES players(player_id),
    old_name   TEXT NOT NULL,
    new_name   TEXT NOT NULL,
    changed_by TEXT NOT NULL,
    changed_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TRIGGER trg_player_rename AFTER UPDATE OF name ON players
WHEN OLD.name <> NEW.name
BEGIN
    INSERT INTO player_name_history (player_id, old_name, new_name, changed_by)
    VALUES (OLD.player_id, OLD.name, NEW.name,
            (SELECT value FROM app_context WHERE key = 'actor'));
END;

CREATE TRIGGER trg_player_rename_unique BEFORE UPDATE OF name ON players
WHEN OLD.name <> NEW.name
BEGIN
    SELECT RAISE(ABORT, 'Another player already has that name')
    WHERE EXISTS (SELECT 1 FROM players
                  WHERE name = NEW.name COLLATE NOCASE AND player_id <> OLD.player_id);
END;

-- New-entry (Emerging) players: mandatory details + per-team entry limit
CREATE TRIGGER trg_new_entry_valid BEFORE INSERT ON players
WHEN NEW.is_new_entry = 1
BEGIN
    SELECT RAISE(ABORT, 'A new-entry player needs a role')
    WHERE NEW.role IS NULL;
    SELECT RAISE(ABORT, 'A new-entry player needs a birth year between 1975 and 2011')
    WHERE NEW.birth_year IS NULL OR NEW.birth_year NOT BETWEEN 1975 AND 2011;
    SELECT RAISE(ABORT, 'A player with that name already exists')
    WHERE EXISTS (SELECT 1 FROM players WHERE name = NEW.name COLLATE NOCASE);
    SELECT RAISE(ABORT, 'This team has used all of its new-player entries')
    WHERE NEW.registered_by_team IS NOT NULL
      AND (SELECT COUNT(*) FROM players WHERE registered_by_team = NEW.registered_by_team)
          >= (SELECT value FROM rules WHERE key = 'max_new_entries_per_team');
END;

-- An established player added by the admin (an international, a star of another league)
-- has no Cricsheet id.  He needs a role and a name nobody else has.
CREATE TRIGGER trg_established_valid BEFORE INSERT ON players
WHEN NEW.is_new_entry = 0 AND NEW.source_id IS NULL
BEGIN
    SELECT RAISE(ABORT, 'An added player needs a role')
    WHERE NEW.role IS NULL;
    SELECT RAISE(ABORT, 'A player with that name already exists')
    WHERE EXISTS (SELECT 1 FROM players WHERE name = NEW.name COLLATE NOCASE);
END;

-- =====================================================================
-- 4. MATCH DATA  (one row per match / appearance / innings; filled by load_data.py)
--    Every career number in section 5 is computed FROM these tables with SQL.
-- =====================================================================
CREATE TABLE matches (
    match_id    INTEGER PRIMARY KEY,
    source_file TEXT UNIQUE,
    season      TEXT NOT NULL,
    match_date  TEXT NOT NULL,
    venue       TEXT,
    team1_id    INTEGER NOT NULL REFERENCES teams(team_id),
    team2_id    INTEGER NOT NULL REFERENCES teams(team_id),
    winner_id   INTEGER REFERENCES teams(team_id)
);

CREATE TABLE match_players (                -- who played (the "matches" count)
    match_id  INTEGER NOT NULL REFERENCES matches(match_id),
    player_id INTEGER NOT NULL REFERENCES players(player_id),
    team_id   INTEGER NOT NULL REFERENCES teams(team_id),
    PRIMARY KEY (match_id, player_id)
);

CREATE TABLE batting_innings (              -- one row per player per innings batted
    match_id  INTEGER NOT NULL REFERENCES matches(match_id),
    player_id INTEGER NOT NULL REFERENCES players(player_id),
    team_id   INTEGER NOT NULL REFERENCES teams(team_id),
    runs      INTEGER NOT NULL CHECK (runs >= 0),
    balls     INTEGER NOT NULL CHECK (balls >= 0),
    fours     INTEGER NOT NULL DEFAULT 0,
    sixes     INTEGER NOT NULL DEFAULT 0,
    is_out    INTEGER NOT NULL CHECK (is_out IN (0, 1)),
    PRIMARY KEY (match_id, player_id)
);

CREATE TABLE bowling_innings (              -- one row per player per innings bowled
    match_id  INTEGER NOT NULL REFERENCES matches(match_id),
    player_id INTEGER NOT NULL REFERENCES players(player_id),
    team_id   INTEGER NOT NULL REFERENCES teams(team_id),
    balls     INTEGER NOT NULL CHECK (balls >= 0),     -- legal deliveries (no wides / no-balls)
    runs      INTEGER NOT NULL CHECK (runs >= 0),      -- runs conceded (byes & leg-byes not charged)
    wickets   INTEGER NOT NULL CHECK (wickets BETWEEN 0 AND 10),
    PRIMARY KEY (match_id, player_id)
);
CREATE INDEX idx_bat_player  ON batting_innings (player_id);
CREATE INDEX idx_bowl_player ON bowling_innings (player_id);
CREATE INDEX idx_mp_player   ON match_players (player_id);

-- =====================================================================
-- 5. CAREER STATS  (one row per player; built from section 4 by an
--    INSERT ... SELECT with GROUP BY in load_data.py)
--    Columns that need match-by-match data are NULL when only career
--    totals are known.
-- =====================================================================
CREATE TABLE player_stats (
    player_id          INTEGER PRIMARY KEY REFERENCES players(player_id),
    matches            INTEGER NOT NULL DEFAULT 0,
    innings            INTEGER NOT NULL DEFAULT 0,
    not_outs           INTEGER NOT NULL DEFAULT 0,
    runs               INTEGER NOT NULL DEFAULT 0,
    balls_faced        INTEGER NOT NULL DEFAULT 0,
    fours              INTEGER NOT NULL DEFAULT 0,
    sixes              INTEGER NOT NULL DEFAULT 0,
    fifties            INTEGER NOT NULL DEFAULT 0,
    hundreds           INTEGER NOT NULL DEFAULT 0,
    high_score         INTEGER NOT NULL DEFAULT 0,
    high_score_not_out INTEGER,                       -- 1 = best score was not out (115*)
    ducks              INTEGER,
    strike_rate        REAL    NOT NULL DEFAULT 0,
    batting_avg        REAL,
    wickets            INTEGER NOT NULL DEFAULT 0,
    balls_bowled       INTEGER NOT NULL DEFAULT 0,
    runs_conceded      INTEGER NOT NULL DEFAULT 0,
    economy            REAL,
    bowling_innings    INTEGER,
    best_bowl_wickets  INTEGER,                       -- best figures, e.g. 5 / 20
    best_bowl_runs     INTEGER,
    four_wkt_hauls     INTEGER,                       -- innings with exactly 4 wickets
    five_wkt_hauls     INTEGER,                       -- innings with 5 or more wickets
    first_season       TEXT,
    last_season        TEXT,
    last_match_year    INTEGER,
    last_team_id       INTEGER REFERENCES teams(team_id)
);

CREATE TABLE player_seasons (
    player_id INTEGER NOT NULL REFERENCES players(player_id),
    season    TEXT    NOT NULL,
    team_id   INTEGER NOT NULL REFERENCES teams(team_id),
    matches   INTEGER NOT NULL,
    runs      INTEGER NOT NULL DEFAULT 0,
    balls     INTEGER NOT NULL DEFAULT 0,
    wickets   INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (player_id, season, team_id)
);

-- Whole T20 career (internationals + all leagues), typed in by the admin or imported
-- from ESPNcricinfo.  It gives established players who have little or no PSL data a
-- fair second route into Platinum / Gold / Silver (see v_t20_rating).
-- The CHECKs stop impossible numbers getting in, whoever types them.
CREATE TABLE t20_career_stats (
    player_id          INTEGER PRIMARY KEY REFERENCES players(player_id) ON DELETE CASCADE,
    matches            INTEGER NOT NULL CHECK (matches > 0),
    innings            INTEGER NOT NULL DEFAULT 0 CHECK (innings BETWEEN 0 AND matches),
    not_outs           INTEGER NOT NULL DEFAULT 0 CHECK (not_outs BETWEEN 0 AND innings),
    runs               INTEGER NOT NULL DEFAULT 0 CHECK (runs >= 0),
    balls_faced        INTEGER NOT NULL DEFAULT 0 CHECK (balls_faced >= 0),
    high_score         INTEGER NOT NULL DEFAULT 0 CHECK (high_score BETWEEN 0 AND runs),
    high_score_not_out INTEGER NOT NULL DEFAULT 0 CHECK (high_score_not_out IN (0, 1)),
    fifties            INTEGER NOT NULL DEFAULT 0 CHECK (fifties  >= 0),
    hundreds           INTEGER NOT NULL DEFAULT 0 CHECK (hundreds >= 0),
    fours              INTEGER CHECK (fours >= 0),
    sixes              INTEGER CHECK (sixes >= 0),
    wickets            INTEGER NOT NULL DEFAULT 0 CHECK (wickets >= 0),
    balls_bowled       INTEGER NOT NULL DEFAULT 0 CHECK (balls_bowled >= 0),
    runs_conceded      INTEGER NOT NULL DEFAULT 0 CHECK (runs_conceded >= 0),
    best_bowl_wickets  INTEGER CHECK (best_bowl_wickets BETWEEN 0 AND 10),
    best_bowl_runs     INTEGER CHECK (best_bowl_runs >= 0),
    four_wkt_hauls     INTEGER CHECK (four_wkt_hauls >= 0),
    five_wkt_hauls     INTEGER CHECK (five_wkt_hauls >= 0),
    source             TEXT NOT NULL DEFAULT 'Entered by admin',
    source_url         TEXT,
    as_of              TEXT,                              -- date the numbers were read
    entered_by         TEXT NOT NULL,
    entered_at         TEXT NOT NULL DEFAULT (datetime('now')),
    CHECK (runs = 0 OR balls_faced > 0),
    CHECK (innings > 0 OR runs = 0),
    CHECK (50 * fifties + 100 * hundreds <= runs),
    CHECK (hundreds = 0 OR high_score >= 100),
    CHECK (fifties + hundreds = 0 OR high_score >= 50),
    CHECK (fifties + hundreds <= innings),
    CHECK (wickets <= balls_bowled),
    CHECK (balls_bowled = 0 OR runs_conceded >= 0),
    CHECK ((best_bowl_wickets IS NULL) = (best_bowl_runs IS NULL)),
    CHECK (best_bowl_wickets IS NULL OR best_bowl_wickets <= wickets),
    CHECK (COALESCE(four_wkt_hauls, 0) * 4 + COALESCE(five_wkt_hauls, 0) * 5 <= wickets),
    CHECK (COALESCE(five_wkt_hauls, 0) = 0 OR best_bowl_wickets IS NULL OR best_bowl_wickets >= 5)
);

-- =====================================================================
-- 6. RATINGS & TIERS
-- =====================================================================
-- Every stat the rating can use, with derived ones (bowling average ...) worked out here.
CREATE VIEW v_player_metrics AS
SELECT p.player_id, p.is_new_entry,
       COALESCE(s.matches, 0)                    AS matches,
       COALESCE(s.balls_faced, 0)                AS balls_faced,
       COALESCE(s.balls_bowled, 0)               AS balls_bowled,
       COALESCE(s.runs, 0)                       AS runs,
       COALESCE(s.strike_rate, 0)                AS strike_rate,
       s.batting_avg,
       COALESCE(s.fifties, 0) + COALESCE(s.hundreds, 0) AS fifty_plus,
       COALESCE(s.hundreds, 0)                   AS hundreds,
       COALESCE(s.high_score, 0)                 AS high_score,
       COALESCE(s.wickets, 0)                    AS wickets,
       s.economy,
       ROUND(s.runs_conceded * 1.0 / NULLIF(s.wickets, 0), 2)  AS bowling_avg,
       ROUND(s.balls_bowled  * 1.0 / NULLIF(s.wickets, 0), 2)  AS bowling_sr,
       s.four_wkt_hauls,
       s.five_wkt_hauls,
       -- best figures as one number: 5/20 -> 4.80, 4/10 -> 3.90 (more wickets first, then fewer runs)
       s.best_bowl_wickets - s.best_bowl_runs / 100.0 AS best_figures
FROM players p
LEFT JOIN player_stats s ON s.player_id = p.player_id;

-- "Unpivot": one row per (player, stat).  This lets ONE join against rating_criteria
-- score every criterion, instead of a hand-written formula per column.
CREATE VIEW v_stat_long AS
          SELECT player_id, 'runs'           AS stat, runs           AS value, balls_faced  AS sample FROM v_player_metrics
UNION ALL SELECT player_id, 'strike_rate',    strike_rate,    balls_faced  FROM v_player_metrics
UNION ALL SELECT player_id, 'batting_avg',    batting_avg,    balls_faced  FROM v_player_metrics
UNION ALL SELECT player_id, 'fifty_plus',     fifty_plus,     balls_faced  FROM v_player_metrics
UNION ALL SELECT player_id, 'hundreds',       hundreds,       balls_faced  FROM v_player_metrics
UNION ALL SELECT player_id, 'high_score',     high_score,     balls_faced  FROM v_player_metrics
UNION ALL SELECT player_id, 'wickets',        wickets,        balls_bowled FROM v_player_metrics
UNION ALL SELECT player_id, 'economy',        economy,        balls_bowled FROM v_player_metrics
UNION ALL SELECT player_id, 'bowling_avg',    bowling_avg,    balls_bowled FROM v_player_metrics
UNION ALL SELECT player_id, 'bowling_sr',     bowling_sr,     balls_bowled FROM v_player_metrics
UNION ALL SELECT player_id, 'four_wkt_hauls', four_wkt_hauls, balls_bowled FROM v_player_metrics
UNION ALL SELECT player_id, 'five_wkt_hauls', five_wkt_hauls, balls_bowled FROM v_player_metrics
UNION ALL SELECT player_id, 'best_figures',   best_figures,   balls_bowled FROM v_player_metrics;

-- Which criteria have data in this database at all?  (Best figures and wicket hauls need
-- match-by-match data; a database built only from career totals has none.)  A criterion
-- with no data for anybody is left out, and each index is scaled back up to 100.
CREATE VIEW v_criteria_available AS
SELECT c.criterion, c.scale, c.weight,
       EXISTS (SELECT 1 FROM v_stat_long s WHERE s.stat = c.criterion AND s.value IS NOT NULL) AS available
FROM rating_criteria c;

-- Points per player per criterion (this is what the "rating breakdown" screen shows).
CREATE VIEW v_rating_breakdown AS
SELECT s.player_id, c.scale, c.criterion, c.label, c.weight, c.poor, c.excellent, c.min_balls,
       s.value, s.sample, a.available,
       CASE WHEN s.value IS NULL OR s.sample < c.min_balls THEN 0.0
            ELSE c.weight * MAX(0.0, MIN(1.0, (s.value - c.poor) / (c.excellent - c.poor)))
       END AS points,
       c.sort_order
FROM rating_criteria c
JOIN v_criteria_available a ON a.criterion = c.criterion
JOIN v_stat_long s          ON s.stat = c.criterion;

-- Batting index and bowling index (each 0-100), the overall rating, rank and tier.
-- (COALESCE(..., 0): a scale with no available criteria gives an index of 0)
--   rating = best index + allrounder_bonus_pct% of the other index
CREATE VIEW v_rating_calc AS
SELECT r.player_id, r.bat_index, r.bowl_index, r.rating, r.basis, r.overall_rank,
       CASE WHEN r.is_new_entry = 1 THEN 'Emerging'
            ELSE COALESCE((SELECT t.tier FROM tier_rules t
                           WHERE t.top_n IS NOT NULL AND r.overall_rank <= t.top_n
                             AND r.rating >= t.min_rating
                           ORDER BY t.rank LIMIT 1),
                          (SELECT tier FROM tier_rules ORDER BY rank DESC LIMIT 1))
       END AS tier
FROM (
    SELECT x.*,
           CASE WHEN x.is_new_entry = 1 THEN NULL
                ELSE ROW_NUMBER() OVER (PARTITION BY x.is_new_entry
                                        ORDER BY x.rating DESC, x.matches DESC, x.player_id)
           END AS overall_rank,
           CASE WHEN x.is_new_entry = 1 THEN 'New entry'
                WHEN x.rating = 0 THEN '-'
                WHEN MIN(x.bat_index, x.bowl_index) >= (SELECT value FROM rules WHERE key = 'allrounder_min_index')
                     THEN 'Bat + Bowl'
                WHEN x.bat_index >= x.bowl_index THEN 'Batting'
                ELSE 'Bowling'
           END AS basis
    FROM (
        SELECT m.player_id, m.is_new_entry, m.matches,
               COALESCE(i.bat_index, 0) AS bat_index, COALESCE(i.bowl_index, 0) AS bowl_index,
               CASE WHEN m.is_new_entry = 1 THEN 0.0
                    ELSE ROUND(MAX(COALESCE(i.bat_index, 0), COALESCE(i.bowl_index, 0))
                               + (SELECT value FROM rules WHERE key = 'allrounder_bonus_pct') / 100.0
                                 * MIN(COALESCE(i.bat_index, 0), COALESCE(i.bowl_index, 0)), 1)
               END AS rating
        FROM v_player_metrics m
        JOIN (SELECT b.player_id,
                     -- points earned / points that could be earned with the data we have, x 100
                     ROUND(COALESCE(SUM(CASE WHEN b.scale = 'batting' THEN b.points END), 0) * 100.0
                           / (SELECT NULLIF(SUM(weight), 0) FROM v_criteria_available
                              WHERE scale = 'batting' AND available), 1) AS bat_index,
                     ROUND(COALESCE(SUM(CASE WHEN b.scale = 'bowling' THEN b.points END), 0) * 100.0
                           / (SELECT NULLIF(SUM(weight), 0) FROM v_criteria_available
                              WHERE scale = 'bowling' AND available), 1) AS bowl_index
              FROM v_rating_breakdown b GROUP BY b.player_id) i ON i.player_id = m.player_id
    ) x
) r;

-- ---------------------------------------------------------------------
-- The T20-CAREER route.  Same criteria, same weights, same formula - only the
-- poor / excellent marks differ (ext_poor, ext_excellent, ext_min_balls).
-- ---------------------------------------------------------------------
CREATE VIEW v_t20_metrics AS
SELECT t.player_id, t.matches, t.balls_faced, t.balls_bowled, t.runs,
       ROUND(t.runs * 100.0 / NULLIF(t.balls_faced, 0), 2)           AS strike_rate,
       ROUND(t.runs * 1.0 / NULLIF(t.innings - t.not_outs, 0), 2)    AS batting_avg,
       t.fifties + t.hundreds                                        AS fifty_plus,
       t.hundreds, t.high_score, t.wickets,
       ROUND(t.runs_conceded * 6.0 / NULLIF(t.balls_bowled, 0), 2)   AS economy,
       ROUND(t.runs_conceded * 1.0 / NULLIF(t.wickets, 0), 2)        AS bowling_avg,
       ROUND(t.balls_bowled  * 1.0 / NULLIF(t.wickets, 0), 2)        AS bowling_sr,
       t.four_wkt_hauls, t.five_wkt_hauls,
       t.best_bowl_wickets - t.best_bowl_runs / 100.0                AS best_figures
FROM t20_career_stats t;

CREATE VIEW v_t20_stat_long AS
          SELECT player_id, 'runs' AS stat, runs AS value, balls_faced AS sample FROM v_t20_metrics
UNION ALL SELECT player_id, 'strike_rate',    strike_rate,    balls_faced  FROM v_t20_metrics
UNION ALL SELECT player_id, 'batting_avg',    batting_avg,    balls_faced  FROM v_t20_metrics
UNION ALL SELECT player_id, 'fifty_plus',     fifty_plus,     balls_faced  FROM v_t20_metrics
UNION ALL SELECT player_id, 'hundreds',       hundreds,       balls_faced  FROM v_t20_metrics
UNION ALL SELECT player_id, 'high_score',     high_score,     balls_faced  FROM v_t20_metrics
UNION ALL SELECT player_id, 'wickets',        wickets,        balls_bowled FROM v_t20_metrics
UNION ALL SELECT player_id, 'economy',        economy,        balls_bowled FROM v_t20_metrics
UNION ALL SELECT player_id, 'bowling_avg',    bowling_avg,    balls_bowled FROM v_t20_metrics
UNION ALL SELECT player_id, 'bowling_sr',     bowling_sr,     balls_bowled FROM v_t20_metrics
UNION ALL SELECT player_id, 'four_wkt_hauls', four_wkt_hauls, balls_bowled FROM v_t20_metrics
UNION ALL SELECT player_id, 'five_wkt_hauls', five_wkt_hauls, balls_bowled FROM v_t20_metrics
UNION ALL SELECT player_id, 'best_figures',   best_figures,   balls_bowled FROM v_t20_metrics;

-- counted = 0 when the admin left that number blank: it is left out of that player's
-- index (scaled back up to 100) instead of counting as zero.
CREATE VIEW v_t20_breakdown AS
SELECT s.player_id, c.scale, c.criterion, c.label, c.weight,
       c.ext_poor AS poor, c.ext_excellent AS excellent, c.ext_min_balls AS min_balls,
       s.value, s.sample, (s.value IS NOT NULL) AS counted,
       CASE WHEN s.value IS NULL OR s.sample < c.ext_min_balls THEN 0.0
            ELSE c.weight * MAX(0.0, MIN(1.0, (s.value - c.ext_poor) / (c.ext_excellent - c.ext_poor)))
       END AS points,
       c.sort_order
FROM rating_criteria c
JOIN v_t20_stat_long s ON s.stat = c.criterion;

CREATE VIEW v_t20_rating AS
SELECT player_id, bat_index, bowl_index,
       ROUND(MAX(bat_index, bowl_index)
             + (SELECT value FROM rules WHERE key = 'allrounder_bonus_pct') / 100.0
               * MIN(bat_index, bowl_index), 1) AS t20_rating
FROM (SELECT player_id,
             COALESCE(ROUND(SUM(CASE WHEN scale = 'batting' THEN points END) * 100.0
                            / NULLIF(SUM(CASE WHEN scale = 'batting' AND counted THEN weight END), 0), 1), 0) AS bat_index,
             COALESCE(ROUND(SUM(CASE WHEN scale = 'bowling' THEN points END) * 100.0
                            / NULLIF(SUM(CASE WHEN scale = 'bowling' AND counted THEN weight END), 0), 1), 0) AS bowl_index
      FROM v_t20_breakdown GROUP BY player_id);

-- Final tier = the BETTER of the two routes.  The PSL ranking is not changed, so a player
-- lifted by his T20 career never pushes anybody else down a tier.
CREATE VIEW v_rating_final AS
SELECT q.player_id, q.bat_index, q.bowl_index, q.rating, q.basis, q.overall_rank,
       q.tier AS psl_tier, q.t20_bat_index, q.t20_bowl_index, q.t20_rating, q.t20_tier,
       CASE WHEN q.is_new_entry = 1 THEN q.tier
            WHEN q.t20_tier IS NOT NULL AND tt.rank < pt.rank THEN q.t20_tier
            ELSE q.tier END AS tier,
       CASE WHEN q.is_new_entry = 1 THEN 'New entry'
            WHEN q.t20_tier IS NOT NULL AND tt.rank < pt.rank THEN 'International T20'
            ELSE 'PSL record' END AS tier_source
FROM (SELECT c.*, p.is_new_entry,
             t.bat_index AS t20_bat_index, t.bowl_index AS t20_bowl_index, t.t20_rating,
             (SELECT r.tier FROM tier_rules r
              WHERE r.min_t20_rating IS NOT NULL AND t.t20_rating >= r.min_t20_rating
              ORDER BY r.rank LIMIT 1) AS t20_tier
      FROM v_rating_calc c
      JOIN players p USING (player_id)
      LEFT JOIN v_t20_rating t USING (player_id)) q
JOIN tier_rules pt       ON pt.tier = q.tier
LEFT JOIN tier_rules tt  ON tt.tier = q.t20_tier;

-- The result is STORED (a materialised view) because the auction triggers read a
-- player's tier on every bid, and ranking 460 players each time would be slow.
-- It is refreshed by the trigger on rating_refresh_log below.
CREATE TABLE player_rating (
    player_id    INTEGER PRIMARY KEY REFERENCES players(player_id),
    bat_index    REAL NOT NULL,
    bowl_index   REAL NOT NULL,
    rating       REAL NOT NULL,
    basis        TEXT NOT NULL,
    overall_rank INTEGER,
    tier         TEXT NOT NULL REFERENCES tier_rules(tier),   -- the tier that counts
    psl_tier     TEXT REFERENCES tier_rules(tier),            -- what the PSL record alone gives
    t20_bat_index  REAL,                                      -- NULL = no T20 career stats
    t20_bowl_index REAL,
    t20_rating   REAL,
    t20_tier     TEXT REFERENCES tier_rules(tier),            -- what the T20 career alone gives
    tier_source  TEXT NOT NULL DEFAULT 'PSL record'
                 CHECK (tier_source IN ('PSL record', 'International T20', 'New entry'))
);

-- Insert a row here (with a reason) and the database re-rates every player.
CREATE TABLE rating_refresh_log (
    refresh_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    reason       TEXT NOT NULL,
    refreshed_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TRIGGER trg_rating_refresh AFTER INSERT ON rating_refresh_log
BEGIN
    DELETE FROM player_rating;
    INSERT INTO player_rating (player_id, bat_index, bowl_index, rating, basis, overall_rank, tier,
                               psl_tier, t20_bat_index, t20_bowl_index, t20_rating, t20_tier, tier_source)
    SELECT player_id, bat_index, bowl_index, rating, basis, overall_rank, tier,
           psl_tier, t20_bat_index, t20_bowl_index, t20_rating, t20_tier, tier_source
    FROM v_rating_final;
END;

-- change a criterion, a tier cut-off or a rating rule -> everybody is re-rated at once
CREATE TRIGGER trg_criteria_changed AFTER UPDATE ON rating_criteria
BEGIN
    INSERT INTO rating_refresh_log (reason) VALUES ('rating criterion ' || NEW.criterion || ' changed');
END;
CREATE TRIGGER trg_tiers_changed AFTER UPDATE ON tier_rules
BEGIN
    INSERT INTO rating_refresh_log (reason) VALUES ('tier rule ' || NEW.tier || ' changed');
END;
CREATE TRIGGER trg_rating_rule_changed AFTER UPDATE OF value ON rules
WHEN NEW.key IN ('allrounder_bonus_pct', 'allrounder_min_index')
BEGIN
    INSERT INTO rating_refresh_log (reason) VALUES ('rule ' || NEW.key || ' changed');
END;

-- adding, correcting or removing a T20 career re-rates everybody
CREATE TRIGGER trg_t20_added AFTER INSERT ON t20_career_stats
BEGIN
    INSERT INTO rating_refresh_log (reason) VALUES ('T20 career stats added for player ' || NEW.player_id);
END;
CREATE TRIGGER trg_t20_changed AFTER UPDATE ON t20_career_stats
BEGIN
    INSERT INTO rating_refresh_log (reason) VALUES ('T20 career stats changed for player ' || NEW.player_id);
END;
CREATE TRIGGER trg_t20_removed AFTER DELETE ON t20_career_stats
BEGIN
    INSERT INTO rating_refresh_log (reason) VALUES ('T20 career stats removed for player ' || OLD.player_id);
END;

-- a debutant has no career to rate: new entries always start in Emerging
CREATE TRIGGER trg_t20_not_new_entry BEFORE INSERT ON t20_career_stats
WHEN (SELECT is_new_entry FROM players WHERE player_id = NEW.player_id) = 1
BEGIN
    SELECT RAISE(ABORT, 'New entries (debutants) always start in Emerging and cannot have career stats');
END;

-- tiers must not move under the teams' feet once the draft has started
CREATE TRIGGER trg_criteria_locked BEFORE UPDATE ON rating_criteria
WHEN (SELECT status FROM draft_state) <> 'setup'
BEGIN
    SELECT RAISE(ABORT, 'Rating criteria can only be changed during the setup phase');
END;
CREATE TRIGGER trg_tiers_locked BEFORE UPDATE ON tier_rules
WHEN (SELECT status FROM draft_state) <> 'setup'
BEGIN
    SELECT RAISE(ABORT, 'Tier rules can only be changed during the setup phase');
END;
CREATE TRIGGER trg_t20_locked_ins BEFORE INSERT ON t20_career_stats
WHEN (SELECT status FROM draft_state) <> 'setup'
BEGIN
    SELECT RAISE(ABORT, 'T20 career stats can only be changed during the setup phase');
END;
CREATE TRIGGER trg_t20_locked_upd BEFORE UPDATE ON t20_career_stats
WHEN (SELECT status FROM draft_state) <> 'setup'
BEGIN
    SELECT RAISE(ABORT, 'T20 career stats can only be changed during the setup phase');
END;
CREATE TRIGGER trg_t20_locked_del BEFORE DELETE ON t20_career_stats
WHEN (SELECT status FROM draft_state) <> 'setup'
BEGIN
    SELECT RAISE(ABORT, 'T20 career stats can only be changed during the setup phase');
END;

-- a newly registered player gets his rating row straight away (always Emerging)
CREATE TRIGGER trg_new_player_rating AFTER INSERT ON players
BEGIN
    INSERT OR REPLACE INTO player_rating (player_id, bat_index, bowl_index, rating, basis, overall_rank, tier,
                                          psl_tier, tier_source)
    VALUES (NEW.player_id, 0, 0, 0,
            CASE WHEN NEW.is_new_entry = 1 THEN 'New entry' ELSE '-' END, NULL,
            (SELECT tier FROM tier_rules ORDER BY rank DESC LIMIT 1),
            (SELECT tier FROM tier_rules ORDER BY rank DESC LIMIT 1),
            CASE WHEN NEW.is_new_entry = 1 THEN 'New entry' ELSE 'PSL record' END);
END;

CREATE VIEW v_player_tier AS
SELECT player_id, tier FROM player_rating;

-- =====================================================================
-- 7. DRAFT
-- =====================================================================
CREATE TABLE draft_state (
    id            INTEGER PRIMARY KEY CHECK (id = 1),
    season_label  TEXT NOT NULL,
    status        TEXT NOT NULL CHECK (status IN ('setup','retention','auction','completed')),
    current_round INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE squad (
    squad_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    team_id     INTEGER NOT NULL REFERENCES teams(team_id),
    player_id   INTEGER NOT NULL UNIQUE REFERENCES players(player_id),  -- a player can only be in one squad
    acquired_via TEXT NOT NULL CHECK (acquired_via IN ('retention','auction','replacement')),
    -- an injury replacement costs nothing: the injured player's contract covers him
    price_lakh  INTEGER NOT NULL CHECK (price_lakh > 0 OR (acquired_via = 'replacement' AND price_lakh = 0)),
    round_no    INTEGER,
    status      TEXT NOT NULL DEFAULT 'fit' CHECK (status IN ('fit','injured')),
    acquired_at TEXT NOT NULL DEFAULT (datetime('now')),
    CHECK ((acquired_via = 'retention'   AND round_no IS NULL)
        OR (acquired_via = 'auction'     AND round_no IS NOT NULL)
        OR (acquired_via = 'replacement' AND round_no IS NULL))
);
-- backup guarantee: exactly one auction pick per team per round
CREATE UNIQUE INDEX one_pick_per_round ON squad (team_id, round_no) WHERE acquired_via = 'auction';

CREATE TABLE lots (
    lot_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    round_no        INTEGER NOT NULL,
    player_id       INTEGER NOT NULL UNIQUE REFERENCES players(player_id),
    nominated_by    INTEGER NOT NULL REFERENCES teams(team_id),
    base_price_lakh INTEGER NOT NULL,
    current_bid_lakh INTEGER NOT NULL,
    current_bidder  INTEGER NOT NULL REFERENCES teams(team_id),
    status          TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','sold')),
    opened_at       TEXT NOT NULL DEFAULT (datetime('now')),
    closed_at       TEXT
);
CREATE UNIQUE INDEX only_one_open_lot ON lots (status) WHERE status = 'open';

CREATE TABLE bids (
    bid_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    lot_id      INTEGER NOT NULL REFERENCES lots(lot_id),
    team_id     INTEGER NOT NULL REFERENCES teams(team_id),
    amount_lakh INTEGER NOT NULL CHECK (amount_lakh > 0),
    placed_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

-- A team that does not want to go higher "passes" at the current price.
-- When the price rises again, that team may come back in (its pass was for the old price).
-- A lot nominated by a bot team is sold once every human team that could still bid has passed.
CREATE TABLE lot_passes (
    lot_id     INTEGER NOT NULL REFERENCES lots(lot_id),
    team_id    INTEGER NOT NULL REFERENCES teams(team_id),
    at_bid_lakh INTEGER NOT NULL,
    passed_at  TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (lot_id, team_id, at_bid_lakh)
);

-- =====================================================================
-- 8. VIEWS
-- =====================================================================
CREATE VIEW v_player_card AS
SELECT p.player_id, p.name, p.is_new_entry, p.role, p.batting_style, p.bowling_style,
       p.birth_year, p.city,
       r.tier, tr.rank AS tier_rank, tr.base_price_lakh, tr.retention_price_lakh,
       r.rating, r.bat_index, r.bowl_index, r.basis AS tier_basis, r.overall_rank,
       r.psl_tier, r.tier_source, r.t20_rating, r.t20_bat_index, r.t20_bowl_index, r.t20_tier,
       CASE WHEN t.player_id IS NULL THEN 0 ELSE 1 END AS has_t20,
       t.matches AS t20_matches, t.runs AS t20_runs, tm.strike_rate AS t20_strike_rate,
       tm.batting_avg AS t20_batting_avg, t.fifties AS t20_fifties, t.hundreds AS t20_hundreds,
       CASE WHEN t.player_id IS NULL THEN NULL
            ELSE t.high_score || CASE WHEN t.high_score_not_out = 1 THEN '*' ELSE '' END END AS t20_best_bat,
       t.wickets AS t20_wickets, tm.economy AS t20_economy, tm.bowling_avg AS t20_bowling_avg,
       CASE WHEN t.best_bowl_wickets IS NULL THEN NULL
            ELSE t.best_bowl_wickets || '/' || t.best_bowl_runs END AS t20_best_bowl,
       t.four_wkt_hauls AS t20_four_wkt, t.five_wkt_hauls AS t20_five_wkt,
       t.source AS t20_source, t.source_url AS t20_source_url, t.as_of AS t20_as_of,
       COALESCE(s.matches, 0)       AS matches,
       COALESCE(s.innings, 0)       AS innings,
       COALESCE(s.not_outs, 0)      AS not_outs,
       COALESCE(s.runs, 0)          AS runs,
       COALESCE(s.balls_faced, 0)   AS balls_faced,
       COALESCE(s.strike_rate, 0)   AS strike_rate,
       s.batting_avg,
       COALESCE(s.fours, 0)         AS fours,
       COALESCE(s.sixes, 0)         AS sixes,
       COALESCE(s.fifties, 0)       AS fifties,
       COALESCE(s.hundreds, 0)      AS hundreds,
       COALESCE(s.fifties, 0) + COALESCE(s.hundreds, 0) AS fifty_plus,
       COALESCE(s.high_score, 0)    AS high_score,
       s.high_score_not_out,
       s.ducks,
       CASE WHEN COALESCE(s.innings, 0) = 0 THEN '-'
            ELSE s.high_score || CASE WHEN s.high_score_not_out = 1 THEN '*' ELSE '' END
       END AS best_bat,
       COALESCE(s.wickets, 0)       AS wickets,
       COALESCE(s.balls_bowled, 0)  AS balls_bowled,
       COALESCE(s.runs_conceded, 0) AS runs_conceded,
       s.economy,
       m.bowling_avg,
       m.bowling_sr,
       s.best_bowl_wickets, s.best_bowl_runs,
       CASE WHEN COALESCE(s.balls_bowled, 0) = 0 THEN '-'
            WHEN s.best_bowl_wickets IS NULL THEN 'n/a'
            ELSE s.best_bowl_wickets || '/' || s.best_bowl_runs
       END AS best_bowl,
       s.four_wkt_hauls,
       s.five_wkt_hauls,
       s.first_season, s.last_season, s.last_match_year,
       lt.name AS last_team,
       s.last_team_id,
       CASE WHEN COALESCE(s.last_match_year, 0) >=
                 (SELECT value FROM rules WHERE key = 'retention_min_year')
            THEN 1 ELSE 0 END AS is_active
FROM players p
JOIN player_rating r     ON r.player_id = p.player_id
JOIN tier_rules tr       ON tr.tier = r.tier
JOIN v_player_metrics m  ON m.player_id = p.player_id
LEFT JOIN player_stats s ON s.player_id = p.player_id
LEFT JOIN teams lt       ON lt.team_id = s.last_team_id
LEFT JOIN t20_career_stats t ON t.player_id = p.player_id
LEFT JOIN v_t20_metrics tm   ON tm.player_id = p.player_id;

CREATE VIEW v_available_players AS
SELECT * FROM v_player_card
WHERE player_id NOT IN (SELECT player_id FROM squad)
  AND player_id NOT IN (SELECT player_id FROM lots);

-- Retention: only players who played for the team in the last two editions
CREATE VIEW v_retention_eligible AS
SELECT s.last_team_id AS team_id, s.player_id
FROM player_stats s
WHERE s.last_match_year >= (SELECT value FROM rules WHERE key = 'retention_min_year');

CREATE VIEW v_team_summary AS
SELECT t.team_id, t.name, t.short_code, t.budget_remaining_lakh,
       (SELECT COUNT(*) FROM squad q WHERE q.team_id = t.team_id) AS squad_size,
       (SELECT COUNT(*) FROM squad q JOIN v_player_tier vt ON vt.player_id = q.player_id
         WHERE q.team_id = t.team_id AND vt.tier = 'Platinum')     AS platinum_count,
       (SELECT COUNT(*) FROM squad q
         WHERE q.team_id = t.team_id AND q.acquired_via = 'retention') AS retained_count
FROM teams t;

CREATE VIEW v_squad_detail AS
SELECT q.team_id, t.name AS team, q.player_id, c.name AS player, c.tier, c.role,
       c.runs, c.strike_rate, c.wickets, c.economy, c.rating, c.tier_basis,
       q.acquired_via, q.price_lakh, q.round_no, q.status
FROM squad q
JOIN teams t         ON t.team_id = q.team_id
JOIN v_player_card c ON c.player_id = q.player_id;

-- =====================================================================
-- 9. TRIGGERS: the rule book, enforced by the database itself
-- =====================================================================
CREATE TRIGGER trg_squad_rules BEFORE INSERT ON squad
BEGIN
    SELECT RAISE(ABORT, 'Retention is only allowed during the retention phase')
    WHERE NEW.acquired_via = 'retention'
      AND (SELECT status FROM draft_state) <> 'retention';

    SELECT RAISE(ABORT, 'Auction purchases are only allowed during the auction phase')
    WHERE NEW.acquired_via = 'auction'
      AND (SELECT status FROM draft_state) <> 'auction';

    -- a replacement only arrives through an injury (see trg_injury_replace) and takes the injured man's place,
    -- so the squad-size and Platinum limits are not hit again
    SELECT RAISE(ABORT, 'A replacement can only be signed for an injured player, once the squads are final')
    WHERE NEW.acquired_via = 'replacement'
      AND ((SELECT status FROM draft_state) <> 'completed'
           OR NOT EXISTS (SELECT 1 FROM injuries WHERE replacement_id = NEW.player_id AND team_id = NEW.team_id));

    SELECT RAISE(ABORT, 'Squad is already full')
    WHERE NEW.acquired_via <> 'replacement'
      AND (SELECT COUNT(*) FROM squad WHERE team_id = NEW.team_id)
          >= (SELECT value FROM rules WHERE key = 'squad_max');

    SELECT RAISE(ABORT, 'Platinum limit reached: a team cannot hold more than the allowed number of Platinum players')
    WHERE NEW.acquired_via <> 'replacement'
      AND (SELECT tier FROM v_player_tier WHERE player_id = NEW.player_id) = 'Platinum'
      AND (SELECT COUNT(*) FROM squad q JOIN v_player_tier vt ON vt.player_id = q.player_id
            WHERE q.team_id = NEW.team_id AND vt.tier = 'Platinum')
          >= (SELECT value FROM rules WHERE key = 'max_platinum');

    SELECT RAISE(ABORT, 'Retention limit reached for this team')
    WHERE NEW.acquired_via = 'retention'
      AND (SELECT COUNT(*) FROM squad WHERE team_id = NEW.team_id AND acquired_via = 'retention')
          >= (SELECT value FROM rules WHERE key = 'max_retentions');

    SELECT RAISE(ABORT, 'Player is not eligible for retention by this team (must have played for them in the last two editions)')
    WHERE NEW.acquired_via = 'retention'
      AND NOT EXISTS (SELECT 1 FROM v_retention_eligible
                      WHERE team_id = NEW.team_id AND player_id = NEW.player_id);

    SELECT RAISE(ABORT, 'Retention price must match the tier retention slab')
    WHERE NEW.acquired_via = 'retention'
      AND NEW.price_lakh <> (SELECT tr.retention_price_lakh FROM tier_rules tr
                             JOIN v_player_tier vt ON vt.tier = tr.tier
                             WHERE vt.player_id = NEW.player_id);

    SELECT RAISE(ABORT, 'Price is below the base price for this tier')
    WHERE NEW.acquired_via = 'auction'
      AND NEW.price_lakh < (SELECT tr.base_price_lakh FROM tier_rules tr
                            JOIN v_player_tier vt ON vt.tier = tr.tier
                            WHERE vt.player_id = NEW.player_id);

    SELECT RAISE(ABORT, 'This team has already picked a player in this round')
    WHERE NEW.acquired_via = 'auction'
      AND EXISTS (SELECT 1 FROM squad
                  WHERE team_id = NEW.team_id AND round_no = NEW.round_no
                    AND acquired_via = 'auction');

    -- budget, keeping enough money back to still fill the minimum squad
    SELECT RAISE(ABORT, 'Insufficient budget (a reserve must remain to fill the minimum squad)')
    WHERE NEW.price_lakh >
          (SELECT budget_remaining_lakh FROM teams WHERE team_id = NEW.team_id)
          - MAX(0, (SELECT value FROM rules WHERE key = 'squad_min')
                   - (SELECT COUNT(*) FROM squad WHERE team_id = NEW.team_id) - 1)
            * (SELECT MIN(base_price_lakh) FROM tier_rules);
END;

CREATE TRIGGER trg_squad_pay AFTER INSERT ON squad
BEGIN
    UPDATE teams SET budget_remaining_lakh = budget_remaining_lakh - NEW.price_lakh
    WHERE team_id = NEW.team_id;
END;

-- retention can be undone while the retention window is open (refund)
CREATE TRIGGER trg_squad_no_delete BEFORE DELETE ON squad
BEGIN
    SELECT RAISE(ABORT, 'Players can only be released during the retention phase')
    WHERE (SELECT status FROM draft_state) NOT IN ('retention', 'setup');
END;

CREATE TRIGGER trg_squad_refund AFTER DELETE ON squad
BEGIN
    UPDATE teams SET budget_remaining_lakh = budget_remaining_lakh + OLD.price_lakh
    WHERE team_id = OLD.team_id;
END;

CREATE TRIGGER trg_bid_rules BEFORE INSERT ON bids
BEGIN
    SELECT RAISE(ABORT, 'Lot is not open')
    WHERE (SELECT status FROM lots WHERE lot_id = NEW.lot_id) <> 'open';

    SELECT RAISE(ABORT, 'Bid must beat the current bid by at least the minimum increment')
    WHERE EXISTS (SELECT 1 FROM bids WHERE lot_id = NEW.lot_id)
      AND NEW.amount_lakh < (SELECT current_bid_lakh FROM lots WHERE lot_id = NEW.lot_id)
                            + (SELECT value FROM rules WHERE key = 'bid_increment_lakh');

    SELECT RAISE(ABORT, 'Opening bid is below the base price')
    WHERE NOT EXISTS (SELECT 1 FROM bids WHERE lot_id = NEW.lot_id)
      AND NEW.amount_lakh < (SELECT base_price_lakh FROM lots WHERE lot_id = NEW.lot_id);
END;

CREATE TRIGGER trg_pass_rules BEFORE INSERT ON lot_passes
BEGIN
    SELECT RAISE(ABORT, 'Lot is not open')
    WHERE (SELECT status FROM lots WHERE lot_id = NEW.lot_id) IS NOT 'open';
    SELECT RAISE(ABORT, 'You hold the highest bid - there is nothing to pass on')
    WHERE (SELECT current_bidder FROM lots WHERE lot_id = NEW.lot_id) = NEW.team_id;
    SELECT RAISE(ABORT, 'A pass must be at the current price')
    WHERE NEW.at_bid_lakh <> (SELECT current_bid_lakh FROM lots WHERE lot_id = NEW.lot_id);
END;


-- =====================================================================
-- 11. THE SEASON: schedule, playing XIs, simulated matches, injuries, trophy
-- =====================================================================
CREATE TABLE season (
    id            INTEGER PRIMARY KEY CHECK (id = 1),
    status        TEXT NOT NULL DEFAULT 'not_started'
                  CHECK (status IN ('not_started', 'league', 'final', 'finished')),
    start_date    TEXT,
    max_per_day   INTEGER CHECK (max_per_day BETWEEN 1 AND 2),     -- the league rule: at most 2 a day
    legs          INTEGER CHECK (legs IN (1, 2)),                  -- play each team once or twice
    champion_id   INTEGER REFERENCES teams(team_id),
    finished_at   TEXT,
    CHECK ((status = 'finished') = (champion_id IS NOT NULL))
);
INSERT INTO season (id) VALUES (1);

CREATE TABLE fixtures (
    match_id      INTEGER PRIMARY KEY,
    match_no      INTEGER NOT NULL UNIQUE,
    stage         TEXT NOT NULL CHECK (stage IN ('league', 'final')),
    match_date    TEXT NOT NULL,                                   -- YYYY-MM-DD
    slot          INTEGER NOT NULL CHECK (slot IN (1, 2)),         -- 1 = 3 pm, 2 = 8 pm
    home_id       INTEGER NOT NULL REFERENCES teams(team_id),
    away_id       INTEGER NOT NULL REFERENCES teams(team_id),
    venue         TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'scheduled' CHECK (status IN ('scheduled', 'played')),
    toss_winner_id INTEGER REFERENCES teams(team_id),
    bat_first_id  INTEGER REFERENCES teams(team_id),
    home_runs INTEGER, home_wkts INTEGER, home_balls INTEGER,
    away_runs INTEGER, away_wkts INTEGER, away_balls INTEGER,
    winner_id     INTEGER REFERENCES teams(team_id),
    result_text   TEXT,
    potm_id       INTEGER REFERENCES players(player_id),             -- player of the match
    played_at     TEXT,
    CHECK (home_id <> away_id),
    CHECK (winner_id IS NULL OR winner_id IN (home_id, away_id)),
    CHECK ((status = 'played') = (winner_id IS NOT NULL)),
    UNIQUE (match_date, slot)                       -- two slots a day = never more than 2 matches a day
);

-- a team never plays twice on the same day
CREATE TRIGGER trg_fixture_one_a_day BEFORE INSERT ON fixtures
BEGIN
    SELECT RAISE(ABORT, 'A team cannot play twice on the same day')
    WHERE EXISTS (SELECT 1 FROM fixtures f WHERE f.match_date = NEW.match_date
                  AND (f.home_id IN (NEW.home_id, NEW.away_id) OR f.away_id IN (NEW.home_id, NEW.away_id)));
    SELECT RAISE(ABORT, 'The schedule needs the final squads: finish the draft first')
    WHERE (SELECT status FROM draft_state) <> 'completed';
    SELECT RAISE(ABORT, 'More matches on that day than the season allows')
    WHERE NEW.slot > (SELECT max_per_day FROM season);
END;

-- the confirmed playing XI of each team for a match, in batting order
CREATE TABLE playing_xi (
    match_id   INTEGER NOT NULL REFERENCES fixtures(match_id) ON DELETE CASCADE,
    team_id    INTEGER NOT NULL REFERENCES teams(team_id),
    player_id  INTEGER NOT NULL REFERENCES players(player_id),
    bat_order  INTEGER NOT NULL CHECK (bat_order BETWEEN 1 AND 11),   -- 11 places, no more
    PRIMARY KEY (match_id, player_id),
    UNIQUE (match_id, team_id, bat_order)
);
CREATE TRIGGER trg_xi_rules BEFORE INSERT ON playing_xi
BEGIN
    SELECT RAISE(ABORT, 'That team is not playing in this match')
    WHERE NEW.team_id NOT IN (SELECT home_id FROM fixtures WHERE match_id = NEW.match_id
                              UNION SELECT away_id FROM fixtures WHERE match_id = NEW.match_id);
    SELECT RAISE(ABORT, 'The match has already been played')
    WHERE (SELECT status FROM fixtures WHERE match_id = NEW.match_id) <> 'scheduled';
    SELECT RAISE(ABORT, 'Only fit players from the team''s own squad can play')
    WHERE NOT EXISTS (SELECT 1 FROM squad WHERE team_id = NEW.team_id AND player_id = NEW.player_id
                      AND status = 'fit');
END;

-- the scorecard of every simulated match
CREATE TABLE match_batting (
    match_id  INTEGER NOT NULL REFERENCES fixtures(match_id) ON DELETE CASCADE,
    player_id INTEGER NOT NULL REFERENCES players(player_id),
    team_id   INTEGER NOT NULL REFERENCES teams(team_id),
    bat_order INTEGER NOT NULL,
    runs INTEGER NOT NULL DEFAULT 0, balls INTEGER NOT NULL DEFAULT 0,
    fours INTEGER NOT NULL DEFAULT 0, sixes INTEGER NOT NULL DEFAULT 0,
    batted    INTEGER NOT NULL DEFAULT 0 CHECK (batted IN (0, 1)),
    is_out    INTEGER NOT NULL DEFAULT 0 CHECK (is_out IN (0, 1)),
    how_out   TEXT,
    PRIMARY KEY (match_id, player_id),
    CHECK (runs >= 4 * fours + 6 * sixes), CHECK (batted = 1 OR (runs = 0 AND balls = 0 AND is_out = 0))
);
CREATE TABLE match_bowling (
    match_id  INTEGER NOT NULL REFERENCES fixtures(match_id) ON DELETE CASCADE,
    player_id INTEGER NOT NULL REFERENCES players(player_id),
    team_id   INTEGER NOT NULL REFERENCES teams(team_id),
    balls INTEGER NOT NULL CHECK (balls BETWEEN 1 AND 24),          -- 4 overs max
    runs  INTEGER NOT NULL CHECK (runs >= 0),
    wickets INTEGER NOT NULL CHECK (wickets BETWEEN 0 AND 10),
    PRIMARY KEY (match_id, player_id)
);

-- every player's season numbers per team: a saved snapshot, refreshed after every match (season.save_season_stats)
CREATE TABLE IF NOT EXISTS season_player_stats (
    season        TEXT    NOT NULL,                          -- e.g. '2027'
    player_id     INTEGER NOT NULL REFERENCES players(player_id),
    team_id       INTEGER NOT NULL REFERENCES teams(team_id),
    player_name   TEXT    NOT NULL,                          -- name at the time of saving
    team_name     TEXT    NOT NULL,
    matches       INTEGER NOT NULL DEFAULT 0,
    bat_innings   INTEGER NOT NULL DEFAULT 0,
    runs          INTEGER NOT NULL DEFAULT 0,
    balls_faced   INTEGER NOT NULL DEFAULT 0,
    fours         INTEGER NOT NULL DEFAULT 0,
    sixes         INTEGER NOT NULL DEFAULT 0,
    not_outs      INTEGER NOT NULL DEFAULT 0,
    highest_score INTEGER NOT NULL DEFAULT 0,
    fifties       INTEGER NOT NULL DEFAULT 0,
    hundreds      INTEGER NOT NULL DEFAULT 0,
    ducks         INTEGER NOT NULL DEFAULT 0,
    bat_average   REAL,
    strike_rate   REAL,
    balls_bowled  INTEGER NOT NULL DEFAULT 0,
    runs_conceded INTEGER NOT NULL DEFAULT 0,
    wickets       INTEGER NOT NULL DEFAULT 0,
    best_bowling  TEXT,
    four_wkt      INTEGER NOT NULL DEFAULT 0,
    five_wkt      INTEGER NOT NULL DEFAULT 0,
    economy       REAL,
    bowl_average  REAL,
    saved_at      TEXT    NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (season, player_id, team_id)
);

-- injuries: the injured player is out for the season; his replacement must be from the SAME tier
CREATE TABLE injuries (
    injury_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    team_id        INTEGER NOT NULL REFERENCES teams(team_id),
    player_id      INTEGER NOT NULL UNIQUE REFERENCES players(player_id),
    match_id       INTEGER REFERENCES fixtures(match_id) ON DELETE SET NULL,
    tier           TEXT NOT NULL REFERENCES tier_rules(tier),        -- his tier when he got injured
    note           TEXT,
    reported_by    TEXT NOT NULL,
    reported_at    TEXT NOT NULL DEFAULT (datetime('now')),
    replacement_id INTEGER UNIQUE REFERENCES players(player_id),
    replaced_at    TEXT
);
CREATE TRIGGER trg_injury_rules BEFORE INSERT ON injuries
BEGIN
    SELECT RAISE(ABORT, 'Injuries are recorded once the season has a schedule')
    WHERE (SELECT status FROM season) NOT IN ('league', 'final');
    SELECT RAISE(ABORT, 'He is not a fit member of that squad')
    WHERE NOT EXISTS (SELECT 1 FROM squad WHERE team_id = NEW.team_id AND player_id = NEW.player_id
                      AND status = 'fit');
    SELECT RAISE(ABORT, 'Tier must be the player''s own tier')
    WHERE NEW.tier <> (SELECT tier FROM v_player_tier WHERE player_id = NEW.player_id);
END;
CREATE TRIGGER trg_injury_out AFTER INSERT ON injuries
BEGIN
    UPDATE squad SET status = 'injured' WHERE player_id = NEW.player_id;
    DELETE FROM playing_xi WHERE player_id = NEW.player_id
       AND match_id IN (SELECT match_id FROM fixtures WHERE status = 'scheduled');
END;
CREATE TRIGGER trg_injury_replace_rules BEFORE UPDATE OF replacement_id ON injuries
BEGIN
    SELECT RAISE(ABORT, 'A replacement has already been signed for this injury')
    WHERE OLD.replacement_id IS NOT NULL;
    SELECT RAISE(ABORT, 'The replacement must come from the same category (tier) as the injured player')
    WHERE (SELECT tier FROM v_player_tier WHERE player_id = NEW.replacement_id) <> OLD.tier;
    SELECT RAISE(ABORT, 'That player is already in a squad')
    WHERE EXISTS (SELECT 1 FROM squad WHERE player_id = NEW.replacement_id);
    SELECT RAISE(ABORT, 'An injured player cannot be a replacement')
    WHERE EXISTS (SELECT 1 FROM injuries WHERE player_id = NEW.replacement_id);
    SELECT RAISE(ABORT, 'The season is over')
    WHERE (SELECT status FROM season) NOT IN ('league', 'final');
END;
CREATE TRIGGER trg_injury_replace AFTER UPDATE OF replacement_id ON injuries
WHEN NEW.replacement_id IS NOT NULL
BEGIN
    INSERT INTO squad (team_id, player_id, acquired_via, price_lakh, round_no)
    VALUES (NEW.team_id, NEW.replacement_id, 'replacement', 0, NULL);
END;

-- results can only be written once, by the simulator
CREATE TRIGGER trg_fixture_played_once BEFORE UPDATE OF status ON fixtures
WHEN OLD.status = 'played'
BEGIN
    SELECT RAISE(ABORT, 'This match has already been played');
END;

-- ---------------------------------------------------------------------
-- How strong is a player / a team?  Effective rating = the better of his PSL rating and his
-- international T20 rating, so T20-classified stars count at their real strength.
-- ---------------------------------------------------------------------
CREATE VIEW v_player_strength AS
SELECT r.player_id, p.name, p.role,
       MAX(r.rating, COALESCE(r.t20_rating, 0))                AS strength,
       MAX(r.bat_index,  COALESCE(r.t20_bat_index, 0))         AS bat_skill,
       MAX(r.bowl_index, COALESCE(r.t20_bowl_index, 0))        AS bowl_skill,
       COALESCE(s.matches, 0) + COALESCE(t.matches, 0)          AS experience,   -- PSL + all T20 matches
       r.tier
FROM player_rating r
JOIN players p USING (player_id)
LEFT JOIN player_stats s USING (player_id)
LEFT JOIN t20_career_stats t USING (player_id);

CREATE VIEW v_team_rating AS
SELECT t.team_id, t.name, t.short_code,
       COUNT(q.player_id)                                        AS squad_size,
       SUM(q.status = 'injured')                                 AS injured,
       ROUND(AVG(CASE WHEN q.status = 'fit' THEN ps.strength END), 1) AS avg_rating,
       ROUND((SELECT AVG(strength) FROM (SELECT ps2.strength FROM squad q2
              JOIN v_player_strength ps2 USING (player_id)
              WHERE q2.team_id = t.team_id AND q2.status = 'fit'
              ORDER BY ps2.strength DESC LIMIT 11)), 1)            AS best_xi_rating,
       ROUND(AVG(CASE WHEN q.status = 'fit' THEN ps.bat_skill END), 1)  AS avg_batting,
       ROUND(AVG(CASE WHEN q.status = 'fit' THEN ps.bowl_skill END), 1) AS avg_bowling,
       ROUND(AVG(CASE WHEN q.status = 'fit' THEN ps.experience END), 0) AS avg_experience
FROM teams t
LEFT JOIN squad q ON q.team_id = t.team_id
LEFT JOIN v_player_strength ps ON ps.player_id = q.player_id
GROUP BY t.team_id;

-- points table: 2 for a win, net run rate as the tie-break (all out = full 20 overs faced)
CREATE VIEW v_team_innings AS
SELECT match_id, home_id AS team_id, home_runs AS runs_for, CASE WHEN home_wkts = 10 THEN 120 ELSE home_balls END AS balls_for,
       away_runs AS runs_against, CASE WHEN away_wkts = 10 THEN 120 ELSE away_balls END AS balls_against, winner_id, stage
FROM fixtures WHERE status = 'played'
UNION ALL
SELECT match_id, away_id, away_runs, CASE WHEN away_wkts = 10 THEN 120 ELSE away_balls END,
       home_runs, CASE WHEN home_wkts = 10 THEN 120 ELSE home_balls END, winner_id, stage
FROM fixtures WHERE status = 'played';

CREATE VIEW v_points_table AS
SELECT t.team_id, t.name, t.short_code,
       COUNT(i.match_id)                                   AS played,
       COALESCE(SUM(i.winner_id = t.team_id), 0)           AS won,
       COALESCE(SUM(i.winner_id <> t.team_id), 0)          AS lost,
       2 * COALESCE(SUM(i.winner_id = t.team_id), 0)       AS points,
       ROUND(COALESCE(SUM(i.runs_for) * 6.0 / NULLIF(SUM(i.balls_for), 0)
                    - SUM(i.runs_against) * 6.0 / NULLIF(SUM(i.balls_against), 0), 0), 3) AS nrr
FROM teams t
LEFT JOIN v_team_innings i ON i.team_id = t.team_id AND i.stage = 'league'
GROUP BY t.team_id;

-- the players' season numbers, updated after every match (built from the scorecards)
CREATE VIEW v_season_batting AS
SELECT b.player_id, p.name, b.team_id, COUNT(*) AS matches, SUM(b.batted) AS innings,
       SUM(b.runs) AS runs, SUM(b.balls) AS balls, SUM(b.fours) AS fours, SUM(b.sixes) AS sixes,
       SUM(b.is_out) AS outs, MAX(b.runs) AS best,
       SUM(b.runs >= 50 AND b.runs < 100) AS fifties, SUM(b.runs >= 100) AS hundreds,
       ROUND(SUM(b.runs) * 100.0 / NULLIF(SUM(b.balls), 0), 1) AS strike_rate,
       ROUND(SUM(b.runs) * 1.0 / NULLIF(SUM(b.is_out), 0), 1)  AS average
FROM match_batting b JOIN players p USING (player_id)
GROUP BY b.player_id;

CREATE VIEW v_season_bowling AS
SELECT w.player_id, p.name, w.team_id, COUNT(*) AS matches, SUM(w.balls) AS balls, SUM(w.runs) AS runs,
       SUM(w.wickets) AS wickets,
       ROUND(SUM(w.runs) * 6.0 / NULLIF(SUM(w.balls), 0), 2)   AS economy,
       ROUND(SUM(w.runs) * 1.0 / NULLIF(SUM(w.wickets), 0), 1) AS average,
       (SELECT w2.wickets || '/' || w2.runs FROM match_bowling w2 WHERE w2.player_id = w.player_id
        ORDER BY w2.wickets DESC, w2.runs LIMIT 1)                AS best
FROM match_bowling w JOIN players p USING (player_id)
GROUP BY w.player_id;
