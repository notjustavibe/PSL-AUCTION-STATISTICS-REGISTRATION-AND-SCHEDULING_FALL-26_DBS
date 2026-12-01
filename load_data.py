"""
Build psl.db from the Cricsheet PSL ball-by-ball JSON files.

    python load_data.py <folder_with_json_files> [--db psl.db]

Download the files from https://cricsheet.org/downloads/psl_json.zip and unzip them.

What happens:
  1. Python reads every match file and writes plain FACTS into SQL tables:
     matches, match_players, batting_innings, bowling_innings (one row per innings).
  2. SQL computes every career number from those facts (CAREER_STATS_SQL below:
     GROUP BY, SUM, MAX, ORDER BY ... LIMIT 1 for best figures, etc.).
  3. SQL rates every player on the rating_criteria table and assigns tiers by rank.
It also seeds the 8 franchises, the rule book and the login accounts.

If psl.db already exists, the players you registered, renames (with their history), team names,
passwords and rule values are carried over into the new database. The draft starts again from
setup. Use --fresh to start completely clean.
"""
import argparse, glob, json, os, sqlite3, sys

from security import hash_password

HERE = os.path.dirname(os.path.abspath(__file__))

# ----- tiers by rank (stored in tier_rules; editable later with one UPDATE) -----
# tier, rank, top_n (cumulative), min_rating, base_price_lakh, retention_price_lakh
T20_FILE = os.path.join(HERE, "data", "t20_career_cricinfo.json")   # shipped ESPNcricinfo careers

TIERS = [
    # tier, rank, top_n, min_rating, base, retention, min_t20_rating
    # A tier is reached EITHER by PSL rank (top_n) OR by a T20-career rating of min_t20_rating.
    ("Platinum", 1,   24, 0, 800, 1200, 88),   # best 24 players  = 8 teams x 3   base 8 Cr, retain 12 Cr
    ("Gold",     2,   60, 0, 400,  800, 58),   # next 36                           base 4 Cr, retain  8 Cr
    ("Silver",   3,  112, 0, 200,  400, 38),   # next 52                           base 2 Cr, retain  4 Cr
    ("Emerging", 4, None, 0,  50,  100, None),  # everyone else + every new entry   base 0.5 Cr, retain 1 Cr
]

# ----- rating criteria (stored in rating_criteria) -----
# criterion, scale, label, weight, poor, excellent, min_balls, sort_order,
#   then the same criterion for a whole T20 career (all leagues + internationals):
#   ext_poor, ext_excellent, ext_min_balls
# points = weight * clamp((value - poor) / (excellent - poor), 0, 1); each scale adds up to 100
CRITERIA = [
    ("runs",           "batting", "Career runs",                 30,    0, 2500,   0, 1,    0, 7000,    0),
    ("strike_rate",    "batting", "Strike rate",                 20,  110,  155, 250, 2,  115,  150, 1000),
    ("batting_avg",    "batting", "Batting average",             20,   15,   40, 250, 3,   18,   35, 1000),
    ("fifty_plus",     "batting", "50+ scores (50s and 100s)",   15,    0,   20,   0, 4,    0,   45,    0),
    ("hundreds",       "batting", "Hundreds",                     5,    0,    3,   0, 5,    0,    4,    0),
    ("high_score",     "batting", "Best score",                  10,   30,  100,   0, 6,   40,  110,    0),
    ("wickets",        "bowling", "Career wickets",              35,    0,  120,   0, 1,    0,  300,    0),
    ("economy",        "bowling", "Economy (runs per over)",     15,   10,    7, 300, 2,    9, 6.75, 1200),
    ("bowling_avg",    "bowling", "Bowling average",             15,   35,   18, 300, 3,   32,   20, 1200),
    ("bowling_sr",     "bowling", "Bowling strike rate",         10,   28,   14, 300, 4,   26,   16, 1200),
    ("best_figures",   "bowling", "Best figures",                10,    2,    5,   0, 5,    2,    5,    0),
    ("four_wkt_hauls", "bowling", "4-wicket hauls",               7,    0,    4,   0, 6,    0,    8,    0),
    ("five_wkt_hauls", "bowling", "5-wicket hauls",               8,    0,    2,   0, 7,    0,    3,    0),
]

RULES = [
    ("budget_lakh",              10_000, "Maximum Budget Per Team"),
    ("max_platinum",                  3, "Max Platinum players per squad"),
    ("squad_min",                    16, "Minimum squad size"),
    ("squad_max",                    20, "Maximum squad size"),
    ("max_retentions",                3, "Max players a team may retain"),
    ("retention_min_year",         2025, "Retention only for players who last played in this year or later"),
    ("bid_increment_lakh",           25, "Minimum raise per bid (25 lakh = 0.25 crore)"),
    ("max_new_entries_per_team",      2, "New (Emerging) players a team may register"),
    ("allrounder_bonus_pct",         30, "Rating = best index + this % of the other index (rewards all-rounders)"),
    ("allrounder_min_index",         35, "Both indexes at least this -> tier is shown as earned by bat + bowl"),
]

TEAMS = [  # (name, code) -- the 8 franchises of the 2026 data = 2027 line-up
    ("Islamabad United", "ISL"), ("Karachi Kings", "KAR"), ("Lahore Qalandars", "LHR"),
    ("Multan Sultans", "MUL"), ("Peshawar Zalmi", "PES"), ("Quetta Gladiators", "QUE"),
    ("Hyderabad Kingsmen", "HYD"), ("Rawalpindiz", "RWP"),
]

NO_BOWLER_CREDIT = {"run out", "retired hurt", "retired out", "obstructing the field",
                    "retired not out", "timed out", "handled the ball", "hit the ball twice"}
NOT_A_DISMISSAL = {"retired hurt", "retired not out"}

# ---------------------------------------------------------------------------------------------
# The SQL that turns innings rows into career numbers. Shown in the app's "How it works" tab.
# ---------------------------------------------------------------------------------------------
CAREER_STATS_SQL = """
INSERT INTO player_stats (
    player_id, matches, innings, not_outs, runs, balls_faced, fours, sixes, fifties, hundreds,
    high_score, high_score_not_out, ducks, strike_rate, batting_avg,
    wickets, balls_bowled, runs_conceded, economy, bowling_innings,
    best_bowl_wickets, best_bowl_runs, four_wkt_hauls, five_wkt_hauls,
    first_season, last_season, last_match_year, last_team_id)
SELECT p.player_id,
       (SELECT COUNT(*) FROM match_players mp WHERE mp.player_id = p.player_id),
       COALESCE(bat.innings, 0), COALESCE(bat.not_outs, 0), COALESCE(bat.runs, 0),
       COALESCE(bat.balls, 0), COALESCE(bat.fours, 0), COALESCE(bat.sixes, 0),
       COALESCE(bat.fifties, 0), COALESCE(bat.hundreds, 0), COALESCE(bat.high_score, 0),
       -- was the best score not out?  (best innings first, not-out wins a tie)
       (SELECT 1 - b.is_out FROM batting_innings b WHERE b.player_id = p.player_id
        ORDER BY b.runs DESC, b.is_out ASC LIMIT 1),
       COALESCE(bat.ducks, 0),
       CASE WHEN bat.balls > 0 THEN ROUND(bat.runs * 100.0 / bat.balls, 2) ELSE 0 END,
       CASE WHEN bat.innings - bat.not_outs > 0
            THEN ROUND(bat.runs * 1.0 / (bat.innings - bat.not_outs), 2) END,
       COALESCE(bowl.wickets, 0), COALESCE(bowl.balls, 0), COALESCE(bowl.runs, 0),
       CASE WHEN bowl.balls > 0 THEN ROUND(bowl.runs * 6.0 / bowl.balls, 2) END,
       bowl.innings,
       -- best figures = most wickets, then fewest runs
       (SELECT b.wickets FROM bowling_innings b WHERE b.player_id = p.player_id
        ORDER BY b.wickets DESC, b.runs ASC LIMIT 1),
       (SELECT b.runs FROM bowling_innings b WHERE b.player_id = p.player_id
        ORDER BY b.wickets DESC, b.runs ASC LIMIT 1),
       bowl.four_wkt, bowl.five_wkt,
       (SELECT m.season FROM match_players mp JOIN matches m USING (match_id)
        WHERE mp.player_id = p.player_id ORDER BY m.match_date LIMIT 1),
       (SELECT m.season FROM match_players mp JOIN matches m USING (match_id)
        WHERE mp.player_id = p.player_id ORDER BY m.match_date DESC, m.match_id DESC LIMIT 1),
       (SELECT CAST(substr(m.match_date, 1, 4) AS INTEGER) FROM match_players mp JOIN matches m USING (match_id)
        WHERE mp.player_id = p.player_id ORDER BY m.match_date DESC, m.match_id DESC LIMIT 1),
       (SELECT mp.team_id FROM match_players mp JOIN matches m USING (match_id)
        WHERE mp.player_id = p.player_id ORDER BY m.match_date DESC, m.match_id DESC LIMIT 1)
FROM players p
LEFT JOIN (SELECT player_id,
                  COUNT(*)                       AS innings,
                  SUM(1 - is_out)                AS not_outs,
                  SUM(runs)                      AS runs,
                  SUM(balls)                     AS balls,
                  SUM(fours)                     AS fours,
                  SUM(sixes)                     AS sixes,
                  SUM(runs BETWEEN 50 AND 99)    AS fifties,
                  SUM(runs >= 100)               AS hundreds,
                  MAX(runs)                      AS high_score,
                  SUM(runs = 0 AND is_out = 1)   AS ducks
           FROM batting_innings GROUP BY player_id) bat ON bat.player_id = p.player_id
LEFT JOIN (SELECT player_id,
                  COUNT(*)                       AS innings,
                  SUM(balls)                     AS balls,
                  SUM(runs)                      AS runs,
                  SUM(wickets)                   AS wickets,
                  SUM(wickets = 4)               AS four_wkt,
                  SUM(wickets >= 5)              AS five_wkt
           FROM bowling_innings GROUP BY player_id) bowl ON bowl.player_id = p.player_id
WHERE p.source_id IS NOT NULL;
"""

SEASONS_SQL = """
INSERT INTO player_seasons (player_id, season, team_id, matches, runs, balls, wickets)
SELECT mp.player_id, m.season, mp.team_id,
       COUNT(*),
       COALESCE(SUM(b.runs), 0),
       COALESCE(SUM(b.balls), 0),
       COALESCE(SUM(w.wickets), 0)
FROM match_players mp
JOIN matches m              ON m.match_id = mp.match_id
LEFT JOIN batting_innings b ON b.match_id = mp.match_id AND b.player_id = mp.player_id
LEFT JOIN bowling_innings w ON w.match_id = mp.match_id AND w.player_id = mp.player_id
GROUP BY mp.player_id, m.season, mp.team_id;
"""


def load_matches(folder):
    files = sorted(glob.glob(os.path.join(folder, "*.json")))
    if not files:
        sys.exit(f"No .json files found in {folder}")
    matches = []
    for f in files:
        with open(f, encoding="utf-8") as fh:
            m = json.load(fh)
        m["_file"] = os.path.basename(f)
        matches.append(m)
    matches.sort(key=lambda m: (m["info"]["dates"][0], m["_file"]))
    return matches


def match_facts(m):
    """
    One match -> plain facts (no career maths here):
      appearances: {source_id: team}
      batting:     {(source_id, team): [runs, balls, fours, sixes, is_out]}
      bowling:     {(source_id, team): [balls, runs, wickets]}
    """
    info = m["info"]
    people = info["registry"]["people"]
    names = {}
    appearances = {}
    for team, plist in info["players"].items():
        for name in plist:
            pid = people[name]
            names[pid] = name
            appearances[pid] = team
    batting, bowling = {}, {}
    for inn in m["innings"]:
        if inn.get("super_over"):
            continue                                   # super overs are excluded from career stats
        team = inn["team"]
        bteam = [t for t in info["teams"] if t != team][0]
        for ov in inn["overs"]:
            for d in ov["deliveries"]:
                bat, bowler = people[d["batter"]], people[d["bowler"]]
                ex = d.get("extras", {})
                br = d["runs"]["batter"]
                b = batting.setdefault((bat, team), [0, 0, 0, 0, 0])
                b[0] += br
                if "wides" not in ex:                  # a wide is not a ball faced
                    b[1] += 1
                if not d["runs"].get("non_boundary"):
                    if br == 4: b[2] += 1
                    elif br == 6: b[3] += 1
                w = bowling.setdefault((bowler, bteam), [0, 0, 0])
                if "wides" not in ex and "noballs" not in ex:
                    w[0] += 1
                w[1] += br + ex.get("wides", 0) + ex.get("noballs", 0)
                for wk in d.get("wickets", []):
                    out = people[wk["player_out"]]
                    o = batting.setdefault((out, team), [0, 0, 0, 0, 0])   # out without facing (run out)
                    if wk["kind"] not in NOT_A_DISMISSAL:
                        o[4] = 1
                    if wk["kind"] not in NO_BOWLER_CREDIT:
                        w[2] += 1
    return names, appearances, batting, bowling


def stumpings_by(matches):
    """The fielder of a stumping is the wicketkeeper (used only to guess roles)."""
    out = {}
    for m in matches:
        people = m["info"]["registry"]["people"]
        for inn in m["innings"]:
            for ov in inn["overs"]:
                for d in ov["deliveries"]:
                    for w in d.get("wickets", []):
                        if w["kind"] == "stumped":
                            for fl in w.get("fielders", []):
                                if fl.get("name") in people:
                                    pid = people[fl["name"]]
                                    out[pid] = out.get(pid, 0) + 1
    return out


def infer_role(runs, wickets, stumps):
    """Cricsheet has no role data, so roles of historical players are inferred from their stats."""
    if stumps >= 2:
        return "Wicketkeeper"
    if wickets >= 10 and runs >= 250:
        return "All-rounder"
    if wickets >= 10:
        return "Bowler"
    return "Batter"


def seed_config(con):
    """Rules, tiers, rating criteria. Shared with upgrade_db.py."""
    con.executemany("INSERT INTO rules VALUES (?,?,?)", RULES)
    con.executemany("INSERT INTO tier_rules (tier, rank, top_n, min_rating, base_price_lakh, retention_price_lakh, "
                    "min_t20_rating) VALUES (?,?,?,?,?,?,?)", TIERS)
    con.executemany("INSERT INTO rating_criteria (criterion, scale, label, weight, poor, excellent, min_balls, "
                    "sort_order, ext_poor, ext_excellent, ext_min_balls) VALUES (?,?,?,?,?,?,?,?,?,?,?)", CRITERIA)


def seed_teams_and_accounts(con):
    budget = dict((k, v) for k, v, _ in RULES)["budget_lakh"]
    for i, (name, code) in enumerate(TEAMS, start=1):
        con.execute("INSERT INTO teams VALUES (?,?,?,?)", (i, name, code, budget))
    # one account per team + admin.  Default password = <code>@2027 (change it in the app)
    for i, (name, code) in enumerate(TEAMS, start=1):
        salt, h = hash_password(f"{code.lower()}@2027")
        con.execute("INSERT INTO accounts(username, role, team_id, salt, pw_hash) VALUES (?,?,?,?,?)",
                    (code.lower(), "team", i, salt, h))
    salt, h = hash_password("admin@2027")
    con.execute("INSERT INTO accounts(username, role, team_id, salt, pw_hash) VALUES ('admin','admin',NULL,?,?)",
                (salt, h))


def read_keepers(db_path):
    """What to carry over from an existing database: everything people typed in, not the stats."""
    if not os.path.exists(db_path):
        return None
    old = sqlite3.connect(db_path)
    old.row_factory = sqlite3.Row
    try:
        k = {
            "rules": [tuple(r) for r in old.execute("SELECT key, value FROM rules")],
            "accounts": [tuple(r) for r in old.execute("SELECT username, salt, pw_hash FROM accounts")],
            "teams": [tuple(r) for r in old.execute("SELECT team_id, name FROM teams")],
            "team_history": [tuple(r) for r in old.execute(
                "SELECT team_id, old_name, new_name, changed_by, changed_at FROM team_name_history ORDER BY history_id")],
            "player_names": [tuple(r) for r in old.execute(
                "SELECT source_id, name FROM players WHERE source_id IS NOT NULL")],
            "player_history": [tuple(r) for r in old.execute(
                "SELECT p.source_id, p.is_new_entry, p.name, h.old_name, h.new_name, h.changed_by, h.changed_at "
                "FROM player_name_history h JOIN players p USING (player_id) ORDER BY h.history_id")],
            "new_entries": [dict(r) for r in old.execute(
                "SELECT name, role, batting_style, bowling_style, birth_year, city, registered_by_team, created_at "
                "FROM players WHERE is_new_entry = 1 ORDER BY player_id")],
            # established players the admin added by hand (no Cricsheet id)
            "established": [dict(r) for r in old.execute(
                "SELECT name, role, batting_style, bowling_style, birth_year, city, created_at "
                "FROM players WHERE is_new_entry = 0 AND source_id IS NULL ORDER BY player_id")],
            "t20": [], "t20_cols": [],
        }
        if old.execute("SELECT 1 FROM sqlite_master WHERE name = 't20_career_stats'").fetchone():
            cur = old.execute("SELECT p.source_id, p.name, t.* FROM t20_career_stats t JOIN players p USING (player_id)")
            k["t20_cols"] = [d[0] for d in cur.description][2:]
            k["t20"] = [tuple(r) for r in cur]
    except sqlite3.Error:
        k = None                                          # an unreadable / very old file: start clean
    old.close()
    return k


def apply_keepers(con, k):
    """Put back registered players, renames (with history), team names and passwords."""
    con.execute("UPDATE app_context SET value = 'carry-over' WHERE key = 'actor'")
    for key, value in k["rules"]:
        con.execute("UPDATE rules SET value = ? WHERE key = ?", (value, key))
    for username, salt, h in k["accounts"]:
        con.execute("UPDATE accounts SET salt = ?, pw_hash = ? WHERE username = ?", (salt, h, username))
    for team_id, name in k["teams"]:
        con.execute("UPDATE teams SET name = ? WHERE team_id = ?", (name, team_id))
    for source_id, name in k["player_names"]:
        con.execute("UPDATE players SET name = ? WHERE source_id = ? AND name <> ?", (name, source_id, name))
    for e in k["new_entries"]:
        cur = con.execute("""INSERT INTO players (name, is_new_entry, role, batting_style, bowling_style, birth_year,
                                                  city, registered_by_team, created_at)
                             VALUES (:name, 1, :role, :batting_style, :bowling_style, :birth_year, :city,
                                     :registered_by_team, :created_at)""", e)
        con.execute("INSERT INTO player_stats (player_id) VALUES (?)", (cur.lastrowid,))
    for e in k.get("established", []):
        cur = con.execute("""INSERT INTO players (name, is_new_entry, role, batting_style, bowling_style, birth_year,
                                                  city, created_at)
                             VALUES (:name, 0, :role, :batting_style, :bowling_style, :birth_year, :city, :created_at)""", e)
        con.execute("INSERT INTO player_stats (player_id) VALUES (?)", (cur.lastrowid,))
    cols = [c for c in k.get("t20_cols", []) if c != "player_id"]
    for row in k.get("t20", []):
        source_id, name, vals = row[0], row[1], dict(zip(k["t20_cols"], row[2:]))
        r = (con.execute("SELECT player_id FROM players WHERE source_id = ?", (source_id,)).fetchone() if source_id
             else con.execute("SELECT player_id FROM players WHERE source_id IS NULL AND is_new_entry = 0 "
                              "AND name = ?", (name,)).fetchone())
        if r:
            con.execute(f"INSERT INTO t20_career_stats (player_id, {', '.join(cols)}) "
                        f"VALUES (?, {', '.join('?' * len(cols))})", (r[0], *[vals[c] for c in cols]))
    # the rename triggers just logged 'carry-over' rows; replace them with the real history
    con.execute("DELETE FROM team_name_history WHERE changed_by = 'carry-over'")
    con.execute("DELETE FROM player_name_history WHERE changed_by = 'carry-over'")
    con.executemany("INSERT INTO team_name_history (team_id, old_name, new_name, changed_by, changed_at) "
                    "VALUES (?,?,?,?,?)", k["team_history"])
    for source_id, is_new, cur_name, old_name, new_name, by, at in k["player_history"]:
        r = (con.execute("SELECT player_id FROM players WHERE source_id = ?", (source_id,)).fetchone() if source_id
             else con.execute("SELECT player_id FROM players WHERE is_new_entry = 1 AND name = ?", (cur_name,)).fetchone())
        if r:
            con.execute("INSERT INTO player_name_history (player_id, old_name, new_name, changed_by, changed_at) "
                        "VALUES (?,?,?,?,?)", (r[0], old_name, new_name, by, at))
    con.execute("UPDATE app_context SET value = 'system' WHERE key = 'actor'")


def build(folder, db_path, matches=None, keep=True):
    """keep=True: carry over registered players, renames and passwords from an existing db_path."""
    matches = matches if matches is not None else load_matches(folder)
    keepers = read_keepers(db_path) if keep else None

    if os.path.exists(db_path):
        os.remove(db_path)
    con = sqlite3.connect(db_path)
    con.execute("PRAGMA foreign_keys = ON")
    with open(os.path.join(HERE, "schema.sql"), encoding="utf-8") as f:
        con.executescript(f.read())
    seed_config(con)
    seed_teams_and_accounts(con)
    con.execute("INSERT INTO draft_state VALUES (1, 'PSL 2027', 'setup', 0)")
    team_id = {name: i for i, (name, _) in enumerate(TEAMS, start=1)}

    def tid(name):
        if name not in team_id:
            sys.exit(f"Unknown team '{name}' in the data - add it to TEAMS in load_data.py")
        return team_id[name]

    # ---- 1. facts
    facts, names = [], {}
    for m in matches:
        n, app, bat, bowl = match_facts(m)
        names.update(n)                                  # matches are in date order: latest name wins
        facts.append((m, app, bat, bowl))

    order = sorted(names, key=lambda p: names[p].lower())
    num = {pid: i for i, pid in enumerate(order, start=1)}
    for pid in order:
        con.execute("INSERT INTO players(player_id, source_id, name) VALUES (?,?,?)", (num[pid], pid, names[pid]))

    for match_id, (m, app, bat, bowl) in enumerate(facts, start=1):
        info = m["info"]
        t1, t2 = (tid(t) for t in info["teams"])
        winner = info.get("outcome", {}).get("winner")
        con.execute("INSERT INTO matches VALUES (?,?,?,?,?,?,?,?)",
                    (match_id, m["_file"], str(info["season"]), info["dates"][0], info.get("venue"),
                     t1, t2, tid(winner) if winner else None))
        con.executemany("INSERT INTO match_players VALUES (?,?,?)",
                        [(match_id, num[p], tid(t)) for p, t in app.items()])
        con.executemany("INSERT INTO batting_innings VALUES (?,?,?,?,?,?,?,?)",
                        [(match_id, num[p], tid(t), *v) for (p, t), v in bat.items()])
        con.executemany("INSERT INTO bowling_innings VALUES (?,?,?,?,?,?)",
                        [(match_id, num[p], tid(t), *v) for (p, t), v in bowl.items()])

    # ---- 2. career numbers: pure SQL
    con.executescript(CAREER_STATS_SQL + SEASONS_SQL)

    # ---- roles (the data has none) are guessed from the stats
    stumps = stumpings_by(matches)
    for r in con.execute("SELECT p.player_id, p.source_id, s.runs, s.wickets FROM players p "
                         "JOIN player_stats s USING(player_id)").fetchall():
        con.execute("UPDATE players SET role = ? WHERE player_id = ?",
                    (infer_role(r[2], r[3], stumps.get(r[1], 0)), r[0]))

    if keepers:
        apply_keepers(con, keepers)

    # ---- 3. rate & tier everybody (the trigger on rating_refresh_log does the work)
    con.execute("INSERT INTO rating_refresh_log (reason) VALUES ('database built from match files')")
    con.commit()

    # ---- 4. whole-T20-career stats (ESPNcricinfo) for established players; admin entries win
    if os.path.exists(T20_FILE):
        import psl_engine
        con.close()
        c2 = psl_engine.connect(db_path)
        psl_engine.import_t20_file(c2, T20_FILE)
        c2.close()
        con = sqlite3.connect(db_path)
    return con, len(matches)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", help="folder containing the PSL .json match files")
    ap.add_argument("--db", default=os.path.join(HERE, "psl.db"))
    ap.add_argument("--fresh", action="store_true",
                    help="start completely clean (default: keep registered players, renames and passwords)")
    a = ap.parse_args()
    con, n = build(a.folder, a.db, keep=not a.fresh)
    p = con.execute("SELECT COUNT(*) FROM players").fetchone()[0]
    print(f"Loaded {n} matches, {p} players into {a.db}")
    for t, c in con.execute("SELECT tier, COUNT(*) FROM v_player_card GROUP BY tier ORDER BY MIN(tier_rank)"):
        print(f"  {t:9s} {c}")
