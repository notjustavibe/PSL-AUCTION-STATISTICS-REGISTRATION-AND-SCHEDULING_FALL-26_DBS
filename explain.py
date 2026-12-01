"""
explain.py - the content of the "How it works" tab (GUI) and menu (text app).

Each topic has a title, a short explanation and a list of items you can RUN against the live
database:
    ("query",  caption, sql)       a read-only SELECT, shown as a table
    ("break",  caption, sql)       an illegal change: the database must refuse it (always rolled back)
    ("schema", caption, [names])   the CREATE statement of tables / views / triggers, from sqlite_master
    ("code",   caption, text)      SQL used by the Python code (shown, not run)
"""
from load_data import CAREER_STATS_SQL

TOPICS = [
    {
        "title": "1. The big picture",
        "text": [
            "The program has three layers:",
            "- gui.py / app.py: the screens. They only ask questions and show answers.",
            "- psl_engine.py: turns a click (\"bid 8.5 Cr\") into SQL statements, inside a transaction.",
            "- psl.db (SQLite): the data AND the rule book. Tables hold the facts, views work out "
            "derived numbers, and triggers refuse anything that breaks a league rule.",
            "Python asks, SQL decides. If Python ever tried something illegal (or you typed raw SQL "
            "into the database), the database itself would refuse it. That is why every rule in "
            "this project is enforced by SQL, not just by the screens.",
            "Why SQL matters here, in one list:",
            "- one file is the single source of truth for every window and every team;",
            "- constraints and triggers make the rules impossible to bypass;",
            "- views keep derived numbers (tiers, budgets, squad counts) always up to date;",
            "- transactions make a sale all-or-nothing (squad row + lot closed + purse reduced);",
            "- GROUP BY / window functions compute career stats and rankings from raw innings.",
        ],
        "items": [
            ("query", "What is inside the database (objects by type)",
             "SELECT type, COUNT(*) AS how_many FROM sqlite_master "
             "WHERE name NOT LIKE 'sqlite_%' GROUP BY type ORDER BY how_many DESC"),
            ("query", "Rows in every table",
             "SELECT 'players' AS table_name, COUNT(*) AS rows FROM players "
             "UNION ALL SELECT 'player_stats', COUNT(*) FROM player_stats "
             "UNION ALL SELECT 'matches', COUNT(*) FROM matches "
             "UNION ALL SELECT 'batting_innings', COUNT(*) FROM batting_innings "
             "UNION ALL SELECT 'bowling_innings', COUNT(*) FROM bowling_innings "
             "UNION ALL SELECT 'squad', COUNT(*) FROM squad "
             "UNION ALL SELECT 'lots', COUNT(*) FROM lots "
             "UNION ALL SELECT 'bids', COUNT(*) FROM bids"),
        ],
    },
    {
        "title": "2. From ball-by-ball data to career stats",
        "text": [
            "load_data.py reads the Cricsheet match files (every ball of every PSL match). Python "
            "does no career maths at all: it only writes plain facts, one row per innings, into "
            "matches, match_players, batting_innings and bowling_innings.",
            "Then ONE SQL statement builds every player's career line: SUM for runs and wickets, "
            "MAX for the best score, SUM(runs BETWEEN 50 AND 99) to count fifties, "
            "SUM(wickets >= 5) to count five-wicket hauls, and ORDER BY wickets DESC, runs ASC "
            "LIMIT 1 to find a bowler's best figures.",
            "Note: if this database was upgraded from career totals (no match files loaded yet), "
            "the innings tables are empty and best figures / hauls show as n/a. Rebuild with "
            "python load_data.py <folder> to fill them.",
        ],
        "items": [
            ("code", "The SQL that computes career stats (from load_data.py)", CAREER_STATS_SQL.strip()),
            ("query", "Best bowling figures in PSL history (from bowling_innings)",
             "SELECT p.name, w.wickets || '/' || w.runs AS figures, w.balls / 6 || '.' || w.balls % 6 AS overs, "
             "m.season, m.match_date FROM bowling_innings w JOIN players p USING (player_id) "
             "JOIN matches m USING (match_id) ORDER BY w.wickets DESC, w.runs ASC LIMIT 10"),
            ("query", "Highest individual scores (from batting_innings)",
             "SELECT p.name, b.runs || CASE WHEN b.is_out = 0 THEN '*' ELSE '' END AS score, b.balls, "
             "m.season FROM batting_innings b JOIN players p USING (player_id) JOIN matches m USING (match_id) "
             "ORDER BY b.runs DESC LIMIT 10"),
            ("query", "Most wickets, with average, economy and strike rate (from player_stats)",
             "SELECT p.name, s.wickets, ROUND(s.runs_conceded * 1.0 / s.wickets, 2) AS average, s.economy, "
             "ROUND(s.balls_bowled * 1.0 / s.wickets, 1) AS strike_rate, s.five_wkt_hauls "
             "FROM player_stats s JOIN players p USING (player_id) WHERE s.wickets > 0 "
             "ORDER BY s.wickets DESC LIMIT 10"),
            ("query", "Most 50+ scores",
             "SELECT p.name, s.fifties, s.hundreds, s.fifties + s.hundreds AS fifty_plus, s.runs, s.batting_avg "
             "FROM player_stats s JOIN players p USING (player_id) ORDER BY fifty_plus DESC, s.runs DESC LIMIT 10"),
        ],
    },
    {
        "title": "3. How a player is rated",
        "text": [
            "Every player gets a BATTING index and a BOWLING index, each from 0 to 100.",
            "Batting looks at career runs, strike rate, batting average, 50+ scores, hundreds and "
            "best score. Bowling looks at career wickets, economy, bowling average, bowling strike "
            "rate, best figures, 4-wicket hauls and 5-wicket hauls.",
            "Each criterion is one row in the rating_criteria table with a weight, a 'poor' value "
            "(0 points) and an 'excellent' value (full points):",
            "    points = weight x clamp((value - poor) / (excellent - poor), 0, 1)",
            "For 'lower is better' stats such as economy, excellent is simply smaller than poor, "
            "so the same formula works. Averages, economy and strike rates only count after a fair "
            "sample (min_balls), so a player with two good matches cannot top the list.",
            "Overall rating = the better index + 30% of the other one, so genuine all-rounders "
            "are rewarded. The 30% is the rule allrounder_bonus_pct.",
            "How SQL does it: the view v_stat_long 'unpivots' each player's stats into one row per "
            "(player, stat). A single JOIN with rating_criteria then scores every criterion for every "
            "player at once (v_rating_breakdown), and GROUP BY adds the points up.",
        ],
        "items": [
            ("query", "The rating criteria (change a row and everybody is re-rated)",
             "SELECT scale, label, weight, poor, excellent, min_balls FROM rating_criteria "
             "ORDER BY scale, sort_order"),
            ("query", "Rating breakdown: Shaheen Shah Afridi",
             "SELECT b.scale, b.label, ROUND(b.value, 2) AS value, b.weight, ROUND(b.points, 1) AS points "
             "FROM v_rating_breakdown b JOIN players p USING (player_id) "
             "WHERE p.name = 'Shaheen Shah Afridi' ORDER BY b.scale, b.sort_order"),
            ("query", "Rating breakdown: Babar Azam",
             "SELECT b.scale, b.label, ROUND(b.value, 2) AS value, b.weight, ROUND(b.points, 1) AS points "
             "FROM v_rating_breakdown b JOIN players p USING (player_id) "
             "WHERE p.name = 'Babar Azam' ORDER BY b.scale, b.sort_order"),
            ("query", "Top 15 rated players",
             "SELECT overall_rank AS rank, name, tier, tier_basis AS earned_by, rating, bat_index, bowl_index "
             "FROM v_player_card WHERE overall_rank IS NOT NULL ORDER BY overall_rank LIMIT 15"),
            ("schema", "The views that do the rating", ["v_stat_long", "v_rating_breakdown", "v_rating_calc"]),
        ],
    },
    {
        "title": "4. How tiers are decided",
        "text": [
            "Tiers come from the RANK of the rating: the best 24 players are Platinum (8 teams x 3, "
            "so the 3-Platinum cap really matters), the next 36 Gold, the next 52 Silver, everyone "
            "else Emerging. Every newly registered player is always Emerging. (Established players "
            "with little PSL data have a second way in - see topic 9.)",
            "The rank is a window function: ROW_NUMBER() OVER (ORDER BY rating DESC). The cut-offs "
            "live in tier_rules (column top_n).",
            "Because every bid checks the player's tier, the result is stored in the table "
            "player_rating (a 'materialised view'). It is refreshed by a trigger: inserting a row "
            "into rating_refresh_log re-rates everybody, and triggers on rating_criteria and "
            "tier_rules insert that row automatically when you change a number.",
            "Tiers are locked once the draft leaves the setup phase (another trigger), so prices "
            "cannot change under the teams' feet.",
        ],
        "items": [
            ("query", "Tiers, how many players, rating range and prices",
             "SELECT t.tier, t.top_n AS cut_off_rank, COUNT(r.player_id) AS players, MIN(r.rating) AS lowest, "
             "MAX(r.rating) AS highest, t.base_price_lakh / 100.0 AS base_cr, t.retention_price_lakh / 100.0 AS retain_cr "
             "FROM tier_rules t LEFT JOIN player_rating r ON r.tier = t.tier GROUP BY t.tier ORDER BY t.rank"),
            ("query", "Window function in action: rank inside each role",
             "SELECT name, role, rating, RANK() OVER (PARTITION BY role ORDER BY rating DESC) AS rank_in_role "
             "FROM v_player_card WHERE is_active = 1 AND is_new_entry = 0 ORDER BY role, rank_in_role LIMIT 40"),
            ("query", "When were the ratings last refreshed, and why",
             "SELECT refresh_id, reason, refreshed_at FROM rating_refresh_log ORDER BY refresh_id DESC LIMIT 10"),
            ("break", "Try to change a tier cut-off (allowed only in the setup phase)",
             "UPDATE tier_rules SET top_n = 30 WHERE tier = 'Platinum'"),
            ("schema", "The refresh triggers", ["trg_rating_refresh", "trg_criteria_changed", "trg_tiers_locked"]),
        ],
    },
    {
        "title": "5. Retention and the auction",
        "text": [
            "Phases are one row in draft_state: setup -> retention -> auction -> completed.",
            "Retention: each team may keep up to 3 players who last played for it in 2025 or later "
            "(view v_retention_eligible), paying the tier's retention price.",
            "Auction, in rounds: every team gets exactly one player per round. One team nominates "
            "(opening at the base price or more), others raise by at least 0.25 Cr, the highest "
            "bid wins. Tables: lots (one per player put on the block), bids (every raise), "
            "lot_passes (a team saying 'not at this price').",
            "A sale is one transaction: insert into squad -> the trigger checks every rule -> "
            "another trigger takes the money from the purse -> the lot is marked sold. If any step "
            "fails, nothing changes.",
            "Before a team is allowed to bid, the engine asks the database 'would this purchase be "
            "legal?' by inserting the squad row inside a SAVEPOINT and rolling it back. So the "
            "screens and the rules can never disagree.",
        ],
        "items": [
            ("query", "Draft phase and round", "SELECT * FROM draft_state"),
            ("query", "Teams: purse, squad size, Platinum count (view v_team_summary)",
             "SELECT name, budget_remaining_lakh / 100.0 AS purse_cr, squad_size, platinum_count, retained_count "
             "FROM v_team_summary ORDER BY team_id"),
            ("query", "Most expensive buys so far",
             "SELECT d.player, d.team, d.tier, d.price_lakh / 100.0 AS price_cr, d.acquired_via, d.round_no "
             "FROM v_squad_detail d ORDER BY d.price_lakh DESC LIMIT 15"),
            ("query", "Bidding wars: lots with the most bids",
             "SELECT p.name AS player, COUNT(b.bid_id) AS bids, MAX(b.amount_lakh) / 100.0 AS final_cr "
             "FROM lots l JOIN players p USING (player_id) JOIN bids b USING (lot_id) "
             "GROUP BY l.lot_id ORDER BY bids DESC LIMIT 10"),
            ("schema", "Tables of the auction", ["lots", "bids", "lot_passes", "squad"]),
        ],
    },
    {
        "title": "6. Rules the database refuses to break",
        "text": [
            "Each button below tries something illegal directly in SQL, inside a transaction that "
            "is always rolled back. You will see the database's own error message: the rule is "
            "enforced no matter which program talks to the database.",
            "Kinds of protection used:",
            "- CHECK constraints (a purse can never go below 0, an account must belong to a team);",
            "- UNIQUE constraints and indexes (a player is in only one squad, only one open lot);",
            "- FOREIGN KEYs (a bid must belong to a real lot and team);",
            "- BEFORE INSERT triggers with RAISE(ABORT, ...) for the league rules (3 Platinum, "
            "squad size, budget reserve, one pick per round, retention rules, bid increments).",
        ],
        "items": [
            ("break", "Spend more than a team's purse",
             "UPDATE teams SET budget_remaining_lakh = budget_remaining_lakh - 1000000 WHERE team_id = 1"),
            ("break", "Give two players the same name",
             "UPDATE players SET name = 'Babar Azam' WHERE name = 'Fakhar Zaman'"),
            ("break", "Register a 12-year-old as a new player",
             "INSERT INTO players (name, is_new_entry, role, birth_year) VALUES ('Too Young Demo', 1, 'Batter', 2014)"),
            ("break", "Retain a player for the wrong price (or outside the retention window)",
             "INSERT INTO squad (team_id, player_id, acquired_via, price_lakh) "
             "VALUES (1, (SELECT player_id FROM players WHERE name = 'Babar Azam'), 'retention', 1)"),
            ("break", "Open two lots at the same time",
             "INSERT INTO lots (round_no, player_id, nominated_by, base_price_lakh, current_bid_lakh, current_bidder) "
             "VALUES (1, (SELECT player_id FROM v_available_players ORDER BY player_id LIMIT 1), 1, 50, 50, 1); "
             "INSERT INTO lots (round_no, player_id, nominated_by, base_price_lakh, current_bid_lakh, current_bidder) "
             "VALUES (1, (SELECT player_id FROM v_available_players ORDER BY player_id LIMIT 1 OFFSET 1), 2, 50, 50, 2)"),
            ("break", "Create a team login that belongs to no team",
             "INSERT INTO accounts (username, role, team_id, salt, pw_hash) VALUES ('ghost', 'team', NULL, x'00', x'00')"),
            ("schema", "The main rule-book trigger", ["trg_squad_rules"]),
            ("query", "Every trigger in the database",
             "SELECT name, tbl_name AS on_table FROM sqlite_master WHERE type = 'trigger' ORDER BY tbl_name, name"),
        ],
    },
    {
        "title": "7. Bot teams and bidding on their players",
        "text": [
            "Bot teams nominate players and bid with a private valuation (base price x a random "
            "factor, fixed for each player so a bot does not change its mind).",
            "When a bot nominates a player, the bots bid among themselves and then the auction "
            "PAUSES for the human teams. Every human team that can still afford to raise sees the "
            "lot and can Bid or Pass. If a human raises, the bots get a chance to respond.",
            "A pass is stored in lot_passes together with the price it was made at. If the price "
            "goes up again, that team is asked again. The lot is sold as soon as every human team "
            "that could still bid has passed (or holds the top bid).",
            "The commissioner can always close a lot early.",
        ],
        "items": [
            ("query", "Passes on the current or recent lots",
             "SELECT l.lot_id, p.name AS player, t.name AS team, lp.at_bid_lakh / 100.0 AS passed_at_cr, lp.passed_at "
             "FROM lot_passes lp JOIN lots l USING (lot_id) JOIN players p ON p.player_id = l.player_id "
             "JOIN teams t ON t.team_id = lp.team_id ORDER BY lp.passed_at DESC LIMIT 20"),
            ("query", "Who nominated, who won (bot or human)",
             "SELECT l.round_no, p.name AS player, n.name AS nominated_by, w.name AS won_by, "
             "l.current_bid_lakh / 100.0 AS price_cr FROM lots l JOIN players p USING (player_id) "
             "JOIN teams n ON n.team_id = l.nominated_by JOIN teams w ON w.team_id = l.current_bidder "
             "ORDER BY l.lot_id DESC LIMIT 20"),
            ("schema", "Pass rules", ["trg_pass_rules"]),
        ],
    },
    {
        "title": "8. Renames with history (X, formerly Twitter)",
        "text": [
            "Renaming a team or player is a plain UPDATE. An AFTER UPDATE trigger writes the old and "
            "new name, who changed it and when into a history table, so the history is kept even "
            "if someone edits the database by hand.",
            "The screens then show 'New Name (formerly Old Name)', and searching by an old name "
            "still finds the player.",
        ],
        "items": [
            ("query", "All renames",
             "SELECT 'team' AS kind, old_name, new_name, changed_by, changed_at FROM team_name_history "
             "UNION ALL SELECT 'player', old_name, new_name, changed_by, changed_at FROM player_name_history "
             "ORDER BY changed_at"),
            ("schema", "The history triggers", ["trg_team_rename", "trg_player_rename"]),
        ],
    },
    {
        "title": "9. Established players: classified on international T20 data",
        "text": [
            "The PSL record alone is unfair to proven players who have played little PSL cricket: "
            "Glenn Maxwell has 9 PSL matches here but 500 T20s and 10,933 runs worldwide. So a tier "
            "has a SECOND way in: a whole-T20-career rating (internationals + every league).",
            "The numbers live in the table t20_career_stats, one row per player. The shipped file "
            "data/t20_career_cricinfo.json holds 38 established players' 'T20s' career rows (T20Is + every T20 league) read from "
            "their ESPNcricinfo profiles; the admin can add or correct anybody in the 'Add player / "
            "T20 stats' tab, including established players who are not in the PSL data at all.",
            "The SAME criteria and weights score it, with bigger marks (rating_criteria.ext_poor / "
            "ext_excellent) because a career is far bigger than a PSL record. The view v_t20_rating "
            "turns it into a T20 rating, and tier_rules.min_t20_rating says how high it must be.",
            "v_rating_final takes the BETTER of the two tiers. The PSL ranking itself is untouched, so "
            "a player lifted by his T20 career never pushes anybody else down; Platinum can therefore "
            "hold a few more than 24 players, and the 3-per-team cap still applies.",
            "CHECK constraints refuse impossible careers (more 50s than innings, a best score above "
            "total runs, best figures without both numbers ...), a trigger refuses career stats for a "
            "debutant (new entries always start Emerging), triggers re-rate everybody after every "
            "change, and the numbers lock when retention opens.",
        ],
        "items": [
            ("query", "Players classified on international T20 data",
             "SELECT name, psl_tier, t20_tier, tier, t20_rating, t20_matches, t20_runs, t20_wickets, matches AS psl_matches "
             "FROM v_player_card WHERE tier_source = 'International T20' ORDER BY t20_rating DESC"),
            ("query", "The two sets of marks for every criterion",
             "SELECT scale, label, weight, poor AS psl_poor, excellent AS psl_excellent, "
             "ext_poor AS t20_poor, ext_excellent AS t20_excellent FROM rating_criteria ORDER BY scale, sort_order"),
            ("query", "Both routes into each tier",
             "SELECT t.tier, t.top_n AS psl_rank_cut, t.min_t20_rating, "
             "SUM(r.tier_source = 'PSL record') AS by_psl, SUM(r.tier_source = 'International T20') AS by_t20 "
             "FROM tier_rules t LEFT JOIN player_rating r ON r.tier = t.tier GROUP BY t.tier ORDER BY t.rank"),
            ("query", "One career, criterion by criterion (Maxwell)",
             "SELECT b.scale, b.label, ROUND(b.value, 2) AS value, b.poor, b.excellent, ROUND(b.points, 1) AS points, b.weight "
             "FROM v_t20_breakdown b JOIN players p USING (player_id) WHERE p.name = 'GJ Maxwell' ORDER BY b.scale, b.sort_order"),
            ("break", "Enter an impossible career: 3 fifties but only 90 runs",
             "INSERT INTO t20_career_stats (player_id, matches, innings, runs, balls_faced, high_score, fifties, entered_by) "
             "SELECT player_id, 10, 10, 90, 70, 60, 3, 'demo' FROM players WHERE is_new_entry = 0 "
             "AND player_id NOT IN (SELECT player_id FROM t20_career_stats) LIMIT 1"),
            ("break", "Give a debutant (new entry) a career",
             "INSERT INTO t20_career_stats (player_id, matches, entered_by) "
             "SELECT player_id, 50, 'demo' FROM players WHERE is_new_entry = 1 LIMIT 1"),
            ("schema", "The table, the deciding view and its triggers",
             ["t20_career_stats", "v_rating_final", "trg_t20_not_new_entry", "trg_t20_added", "trg_t20_locked_upd"]),
        ],
    },
    {
        "title": "10. The season: schedule, playing XIs, simulated matches, injuries",
        "text": [
            "Once the squads are final, v_team_rating shows every team's average rating (fit players only) and "
            "the average of its 11 best. A player's rating here is the better of his PSL rating and his "
            "international T20 rating (view v_player_strength).",
            "The commissioner creates the schedule: every team meets every other team once or twice. "
            "fixtures has UNIQUE (match_date, slot) with slot 1 or 2, so the database itself can never hold "
            "more than two matches on a day, and a trigger stops a team playing twice on the same day.",
            "Before a match both teams confirm 11 fit players in batting order (playing_xi: bat_order 1-11, "
            "unique per team, and a trigger accepts only fit members of the team's own squad).",
            "The simulator plays every ball. Each ball's odds come from the batter's batting skill against "
            "the bowler's bowling skill, both raised by experience (PSL + all T20 matches), the phase of the "
            "innings (powerplay, middle, death) and, when chasing, the required run rate. Bowlers get at "
            "most 4 overs and never two in a row.",
            "The scorecard goes into match_batting and match_bowling. Nothing else is updated by hand: "
            "the points table (v_points_table, with net run rate) and every player's season numbers "
            "(v_season_batting, v_season_bowling) are views over those rows, so they are right after every match.",
            "An injured player is out for the season. His replacement must come from his own tier: the "
            "trigger trg_injury_replace_rules refuses anybody else, and trg_injury_replace then puts the new "
            "man in the squad for free. After the league the top two meet in the final; its winner is the champion.",
        ],
        "items": [
            ("query", "Team ratings (average and best XI)",
             "SELECT name, avg_rating, best_xi_rating, avg_batting, avg_bowling, avg_experience, squad_size, injured "
             "FROM v_team_rating ORDER BY best_xi_rating DESC"),
            ("query", "Schedule: matches per day (never more than 2)",
             "SELECT match_date, COUNT(*) AS matches, GROUP_CONCAT(match_no) AS match_numbers "
             "FROM fixtures GROUP BY match_date ORDER BY match_date"),
            ("query", "Points table",
             "SELECT name, played, won, lost, points, nrr FROM v_points_table ORDER BY points DESC, nrr DESC"),
            ("query", "Season leaders (built from the scorecards)",
             "SELECT name, runs, balls, strike_rate, best, fifties, hundreds FROM v_season_batting ORDER BY runs DESC LIMIT 10"),
            ("query", "Injuries and their same-tier replacements",
             "SELECT t.name AS team, p.name AS injured, i.tier, i.note, r.name AS replacement, "
             "(SELECT tier FROM player_rating WHERE player_id = i.replacement_id) AS replacement_tier "
             "FROM injuries i JOIN teams t USING (team_id) JOIN players p USING (player_id) "
             "LEFT JOIN players r ON r.player_id = i.replacement_id"),
            ("break", "Schedule a third match on one day (slot 3)",
             "INSERT INTO fixtures (match_no, stage, match_date, slot, home_id, away_id, venue) "
             "VALUES (900, 'league', '2027-02-14', 3, 1, 2, 'Gaddafi Stadium, Lahore')"),
            ("break", "Put a 12th player in an XI",
             "INSERT INTO playing_xi (match_id, team_id, player_id, bat_order) "
             "SELECT 1, 1, player_id, 12 FROM players LIMIT 1"),
            ("schema", "The tables and the rules behind them",
             ["fixtures", "playing_xi", "injuries", "trg_fixture_one_a_day", "trg_xi_rules",
              "trg_injury_replace_rules", "trg_injury_replace", "v_points_table"]),
        ],
    },
]

PLAYGROUND_EXAMPLES = [
    "SELECT name, tier, rating, runs, wickets FROM v_player_card ORDER BY rating DESC LIMIT 20",
    "SELECT role, tier, COUNT(*) AS players FROM v_player_card GROUP BY role, tier ORDER BY role, tier",
    "SELECT name, economy, wickets FROM v_player_card WHERE balls_bowled >= 300 ORDER BY economy LIMIT 10",
    "SELECT last_team, COUNT(*) AS active_players FROM v_player_card WHERE is_active = 1 GROUP BY last_team",
    "SELECT name, tier, tier_source, t20_rating, t20_runs, t20_wickets FROM v_player_card WHERE has_t20 = 1 ORDER BY t20_rating DESC",
    "SELECT name, avg_rating, best_xi_rating FROM v_team_rating ORDER BY best_xi_rating DESC",
]
