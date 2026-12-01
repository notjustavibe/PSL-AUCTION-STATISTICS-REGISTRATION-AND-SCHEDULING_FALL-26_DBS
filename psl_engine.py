"""
PSL 2027 draft engine.

All business rules live in the SQL schema (triggers / constraints).  This module
orchestrates them: login, stats browsing, retention, the round-based auction,
new-player entry, renames with history, and optional bot teams for testing.

Money is handled in LAKH (integers).  100 lakh = 1 crore.
"""
import csv
import os
import random
import shutil
import sqlite3
import sys
from contextlib import contextmanager

from security import hash_password, verify_password

HERE = os.path.dirname(os.path.abspath(__file__))
# When packed with PyInstaller, bundled read-only files live in sys._MEIPASS (a temp folder that is
# deleted on exit), so anything that must SURVIVE (psl.db, settings, exports) lives next to the .exe.
FROZEN = getattr(sys, "frozen", False)
RES_DIR = getattr(sys, "_MEIPASS", HERE)                              # bundled, read-only
APP_DIR = os.path.dirname(os.path.abspath(sys.executable)) if FROZEN else HERE   # writable, permanent
DB_PATH = os.environ.get("PSL_DB", os.path.join(APP_DIR, "psl.db"))


class RuleError(Exception):
    """A rule of the league was broken (message is safe to show to the user)."""


# --------------------------------------------------------------------------
# plumbing
# --------------------------------------------------------------------------
def connect(path=DB_PATH):
    bundled = os.path.join(RES_DIR, "psl.db")
    if not os.path.exists(path) and FROZEN and os.path.exists(bundled):
        shutil.copyfile(bundled, path)                 # first run of the .exe: create the working database
    if not os.path.exists(path):
        raise SystemExit(f"Database not found: {path}\nRun:  python load_data.py <folder_with_json_files>")
    conn = sqlite3.connect(path)
    conn.isolation_level = None            # we manage transactions explicitly
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def tx(conn):
    """Atomic block (nestable). Any rule violation raised by SQL becomes a RuleError."""
    conn.execute("SAVEPOINT tx")
    try:
        yield
    except sqlite3.IntegrityError as e:
        conn.execute("ROLLBACK TO tx"); conn.execute("RELEASE tx")
        raise RuleError(_friendly(str(e))) from None
    except BaseException:
        conn.execute("ROLLBACK TO tx"); conn.execute("RELEASE tx")
        raise
    else:
        conn.execute("RELEASE tx")


def _friendly(msg):
    if "UNIQUE constraint failed: squad.player_id" in msg:
        return "That player is already in a squad"
    if "UNIQUE constraint failed: teams.name" in msg:
        return "Another team already uses that name"
    if "CHECK constraint failed" in msg:
        return "Invalid value: " + msg.split("CHECK constraint failed:")[-1].strip()
    return msg


def rule(conn, key):
    return conn.execute("SELECT value FROM rules WHERE key = ?", (key,)).fetchone()[0]


def cr(lakh):
    """lakh -> '12.50 Cr'"""
    return f"{lakh / 100:,.2f} Cr"


def to_lakh(crore_text):
    try:
        v = round(float(crore_text) * 100)
    except ValueError:
        raise RuleError("Please enter an amount in crore, e.g. 8.5")
    if v <= 0:
        raise RuleError("Amount must be positive")
    return v


def set_actor(conn, actor):
    conn.execute("UPDATE app_context SET value = ? WHERE key = 'actor'", (actor,))


def rows(cur):
    return [dict(r) for r in cur.fetchall()]


# --------------------------------------------------------------------------
# accounts
# --------------------------------------------------------------------------
def authenticate(conn, username, password):
    r = conn.execute("SELECT * FROM accounts WHERE username = ?", (username.strip().lower(),)).fetchone()
    if r and verify_password(password, r["salt"], r["pw_hash"]):
        return {"account_id": r["account_id"], "username": r["username"],
                "role": r["role"], "team_id": r["team_id"]}
    return None


def change_password(conn, account, old, new):
    r = conn.execute("SELECT * FROM accounts WHERE account_id = ?", (account["account_id"],)).fetchone()
    if not verify_password(old, r["salt"], r["pw_hash"]):
        raise RuleError("Current password is wrong")
    if len(new) < 6:
        raise RuleError("New password must be at least 6 characters")
    salt, h = hash_password(new)
    conn.execute("UPDATE accounts SET salt = ?, pw_hash = ? WHERE account_id = ?", (salt, h, account["account_id"]))


# --------------------------------------------------------------------------
# name history (Twitter/X style: "X (formerly Twitter)")
# --------------------------------------------------------------------------
def _former_names(conn, kind, ident=None):
    table, col = ("player_name_history", "player_id") if kind == "player" else ("team_name_history", "team_id")
    q = f"SELECT {col} AS k, old_name FROM {table} "
    args = ()
    if ident is not None:
        q += f"WHERE {col} = ? "
        args = (ident,)
    q += "ORDER BY history_id"
    out = {}
    for r in conn.execute(q, args):
        out.setdefault(r["k"], []).append(r["old_name"])
    return out


def name_history(conn, kind, ident):
    table, col = ("player_name_history", "player_id") if kind == "player" else ("team_name_history", "team_id")
    return rows(conn.execute(
        f"SELECT old_name, new_name, changed_by, changed_at FROM {table} WHERE {col} = ? ORDER BY history_id", (ident,)))


def with_formerly(name, former):
    """'Name (formerly A, B)'"""
    return f"{name} (formerly {', '.join(former)})" if former else name


def rename_team(conn, account, team_id, new_name):
    new_name = " ".join(new_name.split())
    if not new_name:
        raise RuleError("Team name cannot be empty")
    if account["role"] == "team" and account["team_id"] != team_id:
        raise RuleError("You can only rename your own team")
    with tx(conn):
        set_actor(conn, account["username"])
        conn.execute("UPDATE teams SET name = ? WHERE team_id = ?", (new_name, team_id))


def rename_player(conn, account, player_id, new_name):
    new_name = " ".join(new_name.split())
    if not new_name:
        raise RuleError("Player name cannot be empty")
    if account["role"] != "admin":
        raise RuleError("Only the commissioner (admin) can edit player names")
    with tx(conn):
        set_actor(conn, account["username"])
        conn.execute("UPDATE players SET name = ? WHERE player_id = ?", (new_name, player_id))


# --------------------------------------------------------------------------
# player stats / browsing
# --------------------------------------------------------------------------
SORTS = {
    "rating":    "rating DESC, matches DESC",
    "runs":      "runs DESC, strike_rate DESC",
    "sr":        "strike_rate DESC, runs DESC",
    "avg":       "batting_avg DESC, runs DESC",
    "hs":        "high_score DESC, high_score_not_out DESC, runs DESC",
    "fifty":     "fifty_plus DESC, hundreds DESC, runs DESC",
    "wickets":   "wickets DESC, economy",
    "bavg":      "bowling_avg ASC, wickets DESC",
    "econ":      "economy ASC, wickets DESC",
    "bsr":       "bowling_sr ASC, wickets DESC",
    "best_bowl": "best_bowl_wickets DESC, best_bowl_runs ASC, wickets DESC",
    "hauls":     "five_wkt_hauls DESC, four_wkt_hauls DESC, wickets DESC",
    "name":      "name COLLATE NOCASE",
    "tier":      "tier_rank, rating DESC",
}
# Rate stats are only meaningful over a decent sample, so sorting by them hides tiny samples.
# key -> (SQL condition, wording shown to the user)
SORT_MINIMUM = {
    "sr":   ("balls_faced >= 120", "at least 120 balls faced"),
    "avg":  ("balls_faced >= 120 AND batting_avg IS NOT NULL", "at least 120 balls faced"),
    "bavg": ("balls_bowled >= 120 AND wickets > 0", "at least 20 overs bowled"),
    "econ": ("balls_bowled >= 120", "at least 20 overs bowled"),
    "bsr":  ("balls_bowled >= 120 AND wickets > 0", "at least 20 overs bowled"),
    "best_bowl": ("best_bowl_wickets IS NOT NULL", "players with match-by-match figures"),
    "hauls": ("five_wkt_hauls IS NOT NULL", "players with match-by-match figures"),
}


def search_players(conn, tier=None, name=None, role=None, active_only=False, available_only=False,
                   sort="rating", limit=None, offset=0, last_team_id=None):
    src = "v_available_players" if available_only else "v_player_card"
    where, args = [], []
    if name:
        where.append("(name LIKE ? OR player_id IN (SELECT player_id FROM player_name_history WHERE old_name LIKE ?))")
        args += [f"%{name}%", f"%{name}%"]
    if tier:
        where.append("tier = ? COLLATE NOCASE"); args.append(tier)
    if role:
        where.append("role = ?"); args.append(role)
    if active_only:
        where.append("is_active = 1")
    if last_team_id:
        where.append("last_team_id = ?"); args.append(last_team_id)
    if sort in SORT_MINIMUM:
        where.append(SORT_MINIMUM[sort][0])
    q = f"SELECT * FROM {src}"
    if where:
        q += " WHERE " + " AND ".join(where)
    q += " ORDER BY " + SORTS.get(sort, SORTS["rating"])
    if limit:
        q += f" LIMIT {int(limit)} OFFSET {int(offset)}"
    res = rows(conn.execute(q, args))
    former = _former_names(conn, "player")
    for r in res:
        r["former"] = former.get(r["player_id"], [])
        r["display_name"] = with_formerly(r["name"], r["former"])
    return res


def count_players(conn, **kw):
    kw = {k: v for k, v in kw.items() if k not in ("limit", "offset")}     # sort can add a minimum-sample filter
    return len(search_players(conn, **kw))


def tier_counts(conn):
    return rows(conn.execute("""SELECT tier, COUNT(*) AS players, MIN(base_price_lakh) AS base_price_lakh,
                                       MIN(retention_price_lakh) AS retention_price_lakh
                                FROM v_player_card GROUP BY tier ORDER BY MIN(tier_rank)"""))


def tier_definitions(conn):
    """Tier rules with the rating range each tier currently covers."""
    res = rows(conn.execute("""SELECT t.*, COUNT(r.player_id) AS players,
                                      MIN(CASE WHEN p.is_new_entry = 0 THEN r.rating END) AS lowest_rating,
                                      MAX(r.rating) AS highest_rating
                               FROM tier_rules t
                               LEFT JOIN player_rating r ON r.tier = t.tier
                               LEFT JOIN players p ON p.player_id = r.player_id
                               GROUP BY t.tier ORDER BY t.rank"""))
    prev = 0
    for t in res:
        t["from_rank"] = prev + 1
        prev = t["top_n"] or prev
    return res


def rating_criteria(conn):
    return rows(conn.execute("""SELECT c.*, a.available FROM rating_criteria c
                                JOIN v_criteria_available a USING (criterion)
                                ORDER BY c.scale, c.sort_order"""))


def rating_breakdown(conn, player_id):
    """Points earned on every criterion (the explanation of a player's tier)."""
    return rows(conn.execute("""SELECT scale, criterion, label, weight, poor, excellent, min_balls, value, sample,
                                       available, ROUND(points, 1) AS points
                                FROM v_rating_breakdown WHERE player_id = ?
                                ORDER BY scale, sort_order""", (player_id,)))


def has_match_data(conn):
    """True when the database was built from the match files (best figures, hauls ... are known)."""
    return conn.execute("SELECT EXISTS (SELECT 1 FROM bowling_innings)").fetchone()[0] == 1


def best_innings(conn, player_id, limit=5):
    """Top batting and bowling innings (needs match-by-match data)."""
    bat = rows(conn.execute("""SELECT m.match_date, m.season, o.name AS opponent, b.runs, b.balls, b.is_out
                               FROM batting_innings b JOIN matches m USING (match_id)
                               JOIN teams o ON o.team_id = CASE WHEN m.team1_id = b.team_id THEN m.team2_id ELSE m.team1_id END
                               WHERE b.player_id = ? ORDER BY b.runs DESC, b.is_out LIMIT ?""", (player_id, limit)))
    bowl = rows(conn.execute("""SELECT m.match_date, m.season, o.name AS opponent, w.wickets, w.runs, w.balls
                                FROM bowling_innings w JOIN matches m USING (match_id)
                                JOIN teams o ON o.team_id = CASE WHEN m.team1_id = w.team_id THEN m.team2_id ELSE m.team1_id END
                                WHERE w.player_id = ? ORDER BY w.wickets DESC, w.runs LIMIT ?""", (player_id, limit)))
    return bat, bowl


def get_player(conn, player_id):
    r = conn.execute("SELECT * FROM v_player_card WHERE player_id = ?", (player_id,)).fetchone()
    if not r:
        raise RuleError("No such player")
    d = dict(r)
    d["former"] = _former_names(conn, "player", player_id).get(player_id, [])
    d["display_name"] = with_formerly(d["name"], d["former"])
    sq = conn.execute("SELECT t.name, q.price_lakh, q.acquired_via FROM squad q JOIN teams t USING(team_id) "
                      "WHERE q.player_id = ?", (player_id,)).fetchone()
    d["squad"] = dict(sq) if sq else None
    d["seasons"] = rows(conn.execute("""SELECT ps.season, t.name AS team, ps.matches, ps.runs, ps.balls, ps.wickets
                                        FROM player_seasons ps JOIN teams t USING(team_id)
                                        WHERE ps.player_id = ? ORDER BY ps.season""", (player_id,)))
    d["history"] = name_history(conn, "player", player_id)
    d["breakdown"] = rating_breakdown(conn, player_id)
    d["t20_breakdown"] = t20_breakdown(conn, player_id)
    d["best_innings"], d["best_spells"] = best_innings(conn, player_id)
    return d


def headline(p):
    """One short line per player: what earned his tier."""
    if p.get("tier_source") == "International T20":
        if (p.get("t20_bowl_index") or 0) > (p.get("t20_bat_index") or 0):
            return f"Intl T20 data: {p['t20_wickets']} wkts, econ {p['t20_economy']}"
        return f"Intl T20 data: {p['t20_runs']} runs @ SR {p['t20_strike_rate']}"
    if p["tier_basis"] == "Bowling":
        return f"{p['wickets']} wkts, econ {p['economy'] if p['economy'] is not None else '-'}"
    if p["tier_basis"] == "Bat + Bowl":
        return f"{p['runs']} runs & {p['wickets']} wkts"
    if p["tier_basis"] in ("New entry", "-"):
        return "new entry" if p["tier_basis"] == "New entry" else "-"
    return f"{p['runs']} runs @ SR {p['strike_rate']:.1f}"


# --------------------------------------------------------------------------
# new-player (Emerging) entry
# --------------------------------------------------------------------------
def register_new_player(conn, account, name, role, birth_year, batting_style=None,
                        bowling_style=None, city=None):
    name = " ".join(name.split())
    if not name:
        raise RuleError("Name is required")
    team_id = account["team_id"] if account["role"] == "team" else None
    if account["role"] == "team" and draft_state(conn)["status"] not in ("setup", "retention"):
        raise RuleError("The new-player entry window is closed (only open before the auction). Ask the commissioner.")
    with tx(conn):
        set_actor(conn, account["username"])
        cur = conn.execute(
            """INSERT INTO players(name, is_new_entry, role, batting_style, bowling_style, birth_year, city,
                                   registered_by_team) VALUES (?,1,?,?,?,?,?,?)""",
            (name, role, batting_style or None, bowling_style or None, birth_year, city or None, team_id))
        pid = cur.lastrowid
        conn.execute("INSERT INTO player_stats(player_id) VALUES (?)", (pid,))
    return pid


def new_entries_left(conn, team_id):
    used = conn.execute("SELECT COUNT(*) FROM players WHERE registered_by_team = ?", (team_id,)).fetchone()[0]
    return max(0, rule(conn, "max_new_entries_per_team") - used)


# --------------------------------------------------------------------------
# admin: add a player, enter a T20 career (the second route into a tier)
# --------------------------------------------------------------------------
# key, label, required?  -- the order of the admin form
T20_FIELDS = [
    ("matches",            "Matches",               True),
    ("innings",            "Innings batted",        False),
    ("not_outs",           "Not outs",              False),
    ("runs",               "Runs",                  False),
    ("balls_faced",        "Balls faced",           False),
    ("high_score",         "Highest score",         False),
    ("high_score_not_out", "Highest score not out (1 = yes)", False),
    ("fifties",            "50s",                   False),
    ("hundreds",           "100s",                  False),
    ("fours",              "4s",                    False),
    ("sixes",              "6s",                    False),
    ("wickets",            "Wickets",               False),
    ("balls_bowled",       "Balls bowled",          False),
    ("runs_conceded",      "Runs conceded",         False),
    ("best_bowl_wickets",  "Best figures: wickets", False),
    ("best_bowl_runs",     "Best figures: runs",    False),
    ("four_wkt_hauls",     "4-wicket hauls",        False),
    ("five_wkt_hauls",     "5-wicket hauls",        False),
]
# blank = 0 for these; blank = "unknown" (NULL) for the rest
T20_ZERO_WHEN_BLANK = {"innings", "not_outs", "runs", "balls_faced", "high_score", "high_score_not_out",
                       "fifties", "hundreds", "wickets", "balls_bowled", "runs_conceded"}


def _require_admin(account):
    if account["role"] != "admin":
        raise RuleError("Only the commissioner (admin) can do this")


def _require_setup(conn, what):
    if draft_state(conn)["status"] != "setup":
        raise RuleError(f"{what} can only be done during the setup phase, before retention starts "
                        "(tiers must not change once teams start spending)")


def add_player(conn, account, name, kind, role, birth_year=None, batting_style=None, bowling_style=None,
               city=None):
    """kind = 'debutant'    -> a new entry: zero stats, always Emerging.
       kind = 'established' -> a proven player who is not in the PSL data (an international, a star of
                               another league).  Starts Emerging; give him a T20 career with set_t20_stats."""
    _require_admin(account)
    if kind == "debutant":
        return register_new_player(conn, account, name, role, birth_year, batting_style, bowling_style, city)
    if kind != "established":
        raise RuleError("Choose debutant or established")
    _require_setup(conn, "Adding an established player")
    name = " ".join((name or "").split())
    if not name:
        raise RuleError("Name is required")
    with tx(conn):
        set_actor(conn, account["username"])
        cur = conn.execute(
            """INSERT INTO players(name, is_new_entry, role, batting_style, bowling_style, birth_year, city)
               VALUES (?,0,?,?,?,?,?)""",
            (name, role or None, batting_style or None, bowling_style or None, birth_year, city or None))
        pid = cur.lastrowid
        conn.execute("INSERT INTO player_stats(player_id) VALUES (?)", (pid,))
    return pid


def clean_t20_stats(raw):
    """Form text -> integers.  Plain-language errors here; the table's CHECKs are the backstop."""
    out = {}
    for key, label, required in T20_FIELDS:
        v = raw.get(key)
        v = "" if v is None else str(v).strip()
        if v == "":
            if required:
                raise RuleError(f"{label} is required")
            out[key] = 0 if key in T20_ZERO_WHEN_BLANK else None
            continue
        try:
            out[key] = int(v.rstrip("*")) if key == "high_score" else int(v)
        except ValueError:
            raise RuleError(f"{label}: whole numbers only (you typed '{v}')")
        if out[key] < 0:
            raise RuleError(f"{label} cannot be negative")
    if str(raw.get("high_score") or "").strip().endswith("*"):          # 120* = not out
        out["high_score_not_out"] = 1
    if out["high_score_not_out"] not in (0, 1):
        raise RuleError("Highest score not out: 1 = yes, 0 = no")
    s = out
    if s["matches"] == 0:
        raise RuleError("Matches must be at least 1")
    if s["innings"] > s["matches"]:
        raise RuleError("Innings cannot be more than matches")
    if s["not_outs"] > s["innings"]:
        raise RuleError("Not outs cannot be more than innings")
    if s["runs"] and not s["balls_faced"]:
        raise RuleError("Balls faced is needed to work out the strike rate")
    if s["high_score"] > s["runs"]:
        raise RuleError("Highest score cannot be more than total runs")
    if s["fifties"] + s["hundreds"] > s["innings"]:
        raise RuleError("More 50s + 100s than innings")
    if s["hundreds"] and s["high_score"] < 100:
        raise RuleError("A player with a hundred has a highest score of 100 or more")
    if s["fifties"] and s["high_score"] < 50:
        raise RuleError("A player with a fifty has a highest score of 50 or more")
    if s["wickets"] > s["balls_bowled"]:
        raise RuleError("More wickets than balls bowled")
    if (s["best_bowl_wickets"] is None) != (s["best_bowl_runs"] is None):
        raise RuleError("Best figures need both wickets and runs (e.g. 4 and 19 for 4/19), or leave both blank")
    if s["best_bowl_wickets"] is not None and s["best_bowl_wickets"] > s["wickets"]:
        raise RuleError("Best figures have more wickets than the career total")
    return out


def set_t20_stats(conn, account, player_id, raw, source="Entered by admin", source_url=None, as_of=None):
    """Add or replace a player's whole-T20-career numbers. Re-rates everybody (trigger)."""
    _require_admin(account)
    _require_setup(conn, "Changing T20 career stats")
    s = clean_t20_stats(raw)
    cols = [k for k, _, _ in T20_FIELDS]
    with tx(conn):
        set_actor(conn, account["username"])
        conn.execute(f"""INSERT INTO t20_career_stats (player_id, {', '.join(cols)}, source, source_url, as_of, entered_by)
                         VALUES (?, {', '.join('?' * len(cols))}, ?, ?, ?, ?)
                         ON CONFLICT (player_id) DO UPDATE SET
                         {', '.join(f'{c} = excluded.{c}' for c in cols)},
                         source = excluded.source, source_url = excluded.source_url, as_of = excluded.as_of,
                         entered_by = excluded.entered_by, entered_at = datetime('now')""",
                     (player_id, *[s[c] for c in cols], source or "Entered by admin", source_url or None,
                      as_of or None, account["username"]))
    return get_player(conn, player_id)


def delete_t20_stats(conn, account, player_id):
    _require_admin(account)
    _require_setup(conn, "Removing T20 career stats")
    with tx(conn):
        conn.execute("DELETE FROM t20_career_stats WHERE player_id = ?", (player_id,))


def get_t20_stats(conn, player_id):
    r = conn.execute("SELECT * FROM t20_career_stats WHERE player_id = ?", (player_id,)).fetchone()
    return dict(r) if r else None


def t20_breakdown(conn, player_id):
    return rows(conn.execute("""SELECT scale, criterion, label, weight, poor, excellent, min_balls, value, sample,
                                       counted, ROUND(points, 1) AS points
                                FROM v_t20_breakdown WHERE player_id = ?
                                ORDER BY scale, sort_order""", (player_id,)))


def t20_players(conn):
    """Everybody with a T20 career on file, best T20 rating first."""
    return rows(conn.execute("""SELECT c.player_id, c.name, c.role, c.tier, c.psl_tier, c.t20_tier, c.tier_source,
                                       c.t20_rating, c.t20_matches, c.t20_runs, c.t20_strike_rate, c.t20_wickets,
                                       c.t20_economy, c.t20_source, c.t20_as_of, c.matches AS psl_matches,
                                       t.entered_by
                                FROM v_player_card c JOIN t20_career_stats t USING (player_id)
                                ORDER BY c.t20_rating DESC, c.name"""))


def import_t20_file(conn, path, actor="system", overwrite=False):
    """Load data/t20_career_cricinfo.json.  Players are matched by their name in this database.
    Returns (imported names, names not found).  Existing entries are kept unless overwrite=True,
    so an admin's own corrections survive a re-import."""
    import json
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    cols = [k for k, _, _ in T20_FIELDS]
    done, missing = [], []
    with tx(conn):
        set_actor(conn, actor)
        for p in data["players"]:
            r = conn.execute("SELECT player_id FROM players WHERE name = ? COLLATE NOCASE AND is_new_entry = 0",
                             (p["name"],)).fetchone()
            if not r:
                missing.append(p["name"]); continue
            if not overwrite and conn.execute("SELECT 1 FROM t20_career_stats WHERE player_id = ?", (r[0],)).fetchone():
                continue
            s = clean_t20_stats(p)
            conn.execute(f"""INSERT OR REPLACE INTO t20_career_stats
                             (player_id, {', '.join(cols)}, source, source_url, as_of, entered_by)
                             VALUES (?, {', '.join('?' * len(cols))}, ?, ?, ?, ?)""",
                         (r[0], *[s[c] for c in cols], "ESPNcricinfo (international T20 data)", p.get("source_url"),
                          p.get("as_of") or data.get("as_of"), actor))
            done.append(p["name"])
    return done, missing


# --------------------------------------------------------------------------
# teams & squads
# --------------------------------------------------------------------------
def all_teams(conn):
    res = rows(conn.execute("SELECT * FROM v_team_summary ORDER BY team_id"))
    former = _former_names(conn, "team")
    for r in res:
        r["former"] = former.get(r["team_id"], [])
        r["display_name"] = with_formerly(r["name"], r["former"])
    return res


def team_summary(conn, team_id):
    r = conn.execute("SELECT * FROM v_team_summary WHERE team_id = ?", (team_id,)).fetchone()
    d = dict(r)
    d["former"] = _former_names(conn, "team", team_id).get(team_id, [])
    d["display_name"] = with_formerly(d["name"], d["former"])
    d["spendable_lakh"] = spendable(conn, team_id)
    return d


def squad(conn, team_id):
    return rows(conn.execute("""SELECT d.*, c.matches, c.sixes FROM v_squad_detail d
                                JOIN v_player_card c USING(player_id)
                                WHERE d.team_id = ?
                                ORDER BY CASE d.acquired_via WHEN 'retention' THEN 0 ELSE 1 END,
                                         d.round_no, d.price_lakh DESC""", (team_id,)))


def spendable(conn, team_id):
    """Largest price this team may pay for its NEXT player (keeps money back to reach the minimum squad)."""
    s = conn.execute("SELECT budget_remaining_lakh, squad_size FROM v_team_summary WHERE team_id = ?",
                     (team_id,)).fetchone()
    min_price = conn.execute("SELECT MIN(base_price_lakh) FROM tier_rules").fetchone()[0]
    reserve = max(0, rule(conn, "squad_min") - s["squad_size"] - 1) * min_price
    return max(0, s["budget_remaining_lakh"] - reserve)


def team_finished(conn, team_id):
    s = conn.execute("SELECT budget_remaining_lakh, squad_size FROM v_team_summary WHERE team_id = ?",
                     (team_id,)).fetchone()
    if s["squad_size"] >= rule(conn, "squad_max"):
        return True
    min_price = conn.execute("SELECT MIN(base_price_lakh) FROM tier_rules").fetchone()[0]
    return s["squad_size"] >= rule(conn, "squad_min") and s["budget_remaining_lakh"] < min_price


# --------------------------------------------------------------------------
# draft phases
# --------------------------------------------------------------------------
def draft_state(conn):
    return dict(conn.execute("SELECT * FROM draft_state WHERE id = 1").fetchone())


def start_retention(conn):
    if draft_state(conn)["status"] != "setup":
        raise RuleError("Retention can only be started from the setup phase")
    conn.execute("UPDATE draft_state SET status = 'retention' WHERE id = 1")


def retention_candidates(conn, team_id):
    """Players who last played for this team in the last two editions."""
    res = rows(conn.execute("""
        SELECT c.*, (SELECT 1 FROM squad q WHERE q.player_id = c.player_id) AS taken
        FROM v_retention_eligible e JOIN v_player_card c ON c.player_id = e.player_id
        WHERE e.team_id = ? ORDER BY c.tier_rank, c.rating DESC""", (team_id,)))
    former = _former_names(conn, "player")
    for r in res:
        r["former"] = former.get(r["player_id"], [])
        r["display_name"] = with_formerly(r["name"], r["former"])
    return res


def retain_player(conn, team_id, player_id):
    p = get_player(conn, player_id)
    with tx(conn):
        conn.execute("INSERT INTO squad(team_id, player_id, acquired_via, price_lakh) VALUES (?,?, 'retention', ?)",
                     (team_id, player_id, p["retention_price_lakh"]))
    return p


def unretain_player(conn, team_id, player_id):
    with tx(conn):
        n = conn.execute("DELETE FROM squad WHERE team_id = ? AND player_id = ? AND acquired_via = 'retention'",
                         (team_id, player_id)).rowcount
        if not n:
            raise RuleError("That player is not one of your retained players")


def start_auction(conn):
    if draft_state(conn)["status"] != "retention":
        raise RuleError("The auction can only start after the retention phase")
    conn.execute("UPDATE draft_state SET status = 'auction', current_round = 1 WHERE id = 1")
    _advance_round(conn)


def finalize_draft(conn):
    st = draft_state(conn)
    if st["status"] != "auction":
        raise RuleError("No auction in progress")
    if current_lot(conn):
        raise RuleError("Close the open lot first")
    short = [t["name"] for t in all_teams(conn) if t["squad_size"] < rule(conn, "squad_min")]
    if short:
        raise RuleError("These teams are below the minimum squad size: " + ", ".join(short))
    conn.execute("UPDATE draft_state SET status = 'completed' WHERE id = 1")


def reset_draft(conn):
    """Wipe the draft (squads, lots, bids), refund budgets. Players, stats and rename history are kept."""
    with tx(conn):
        # the season goes first: it is built on the squads
        for t in ("playing_xi", "match_batting", "match_bowling", "injuries", "fixtures"):
            conn.execute(f"DELETE FROM {t}")
        conn.execute("UPDATE season SET status = 'not_started', start_date = NULL, max_per_day = NULL, legs = NULL, "
                     "champion_id = NULL, finished_at = NULL")
        conn.execute("UPDATE draft_state SET status = 'setup', current_round = 0 WHERE id = 1")
        conn.execute("DELETE FROM bids")
        conn.execute("DELETE FROM lot_passes")
        conn.execute("DELETE FROM lots")
        conn.execute("DELETE FROM squad")      # refund trigger restores budgets
        conn.execute("UPDATE teams SET budget_remaining_lakh = ?", (rule(conn, "budget_lakh"),))


# --------------------------------------------------------------------------
# auction rounds
# --------------------------------------------------------------------------
def round_order(conn, rnd=None):
    rnd = rnd or draft_state(conn)["current_round"]
    ids = [r[0] for r in conn.execute("SELECT team_id FROM teams ORDER BY team_id")]
    k = (rnd - 1) % len(ids)               # nomination order rotates each round
    return ids[k:] + ids[:k]


def round_status(conn):
    """Per team, in nomination order: picked / waiting / finished for the current round."""
    st = draft_state(conn)
    out = []
    names = {t["team_id"]: t["name"] for t in all_teams(conn)}
    for tid in round_order(conn):
        pick = conn.execute("""SELECT c.name, q.price_lakh FROM squad q JOIN v_player_card c USING(player_id)
                               WHERE q.team_id = ? AND q.round_no = ? AND q.acquired_via = 'auction'""",
                            (tid, st["current_round"])).fetchone()
        if pick:
            state = "picked"
        elif team_finished(conn, tid):
            state = "finished"
        else:
            state = "waiting"
        out.append({"team_id": tid, "name": names[tid], "state": state,
                    "player": pick["name"] if pick else None,
                    "price_lakh": pick["price_lakh"] if pick else None})
    return out


def pending_teams(conn):
    return [r["team_id"] for r in round_status(conn) if r["state"] == "waiting"]


def next_nominator(conn):
    """Nomination rotates through the teams still waiting for their pick this round,
    starting after whoever nominated last (so a team that lost its lot is not asked again at once)."""
    pend = pending_teams(conn)
    if not pend:
        return None
    rnd = draft_state(conn)["current_round"]
    order = round_order(conn)
    last = conn.execute("SELECT nominated_by FROM lots WHERE round_no = ? ORDER BY lot_id DESC LIMIT 1",
                        (rnd,)).fetchone()
    if not last:
        return pend[0]
    i = order.index(last[0])
    for k in range(1, len(order) + 1):
        t = order[(i + k) % len(order)]
        if t in pend:
            return t


def _advance_round(conn):
    while True:
        st = draft_state(conn)
        if st["status"] != "auction":
            return
        if all(team_finished(conn, t) for t in round_order(conn)):
            conn.execute("UPDATE draft_state SET status = 'completed' WHERE id = 1")
            return
        if pending_teams(conn):
            return
        conn.execute("UPDATE draft_state SET current_round = current_round + 1 WHERE id = 1")


def current_lot(conn):
    r = conn.execute("""SELECT l.*, c.name AS player, c.tier, c.role, c.runs, c.strike_rate, c.matches,
                               c.wickets, c.economy, c.rating, c.tier_basis, c.best_bat, c.best_bowl,
                               n.name AS nominator, b.name AS bidder
                        FROM lots l JOIN v_player_card c USING(player_id)
                        JOIN teams n ON n.team_id = l.nominated_by
                        JOIN teams b ON b.team_id = l.current_bidder
                        WHERE l.status = 'open'""").fetchone()
    return dict(r) if r else None


def _dry_run(conn, team_id, player_id, price, rnd):
    """Ask the database triggers whether this purchase would be legal, then roll it back."""
    conn.execute("SAVEPOINT dry")
    try:
        conn.execute("INSERT INTO squad(team_id, player_id, acquired_via, price_lakh, round_no) "
                     "VALUES (?,?, 'auction', ?, ?)", (team_id, player_id, price, rnd))
    except sqlite3.IntegrityError as e:
        raise RuleError(_friendly(str(e))) from None
    finally:
        conn.execute("ROLLBACK TO dry")
        conn.execute("RELEASE dry")


def can_acquire(conn, team_id, player_id, price, rnd=None):
    """(True, '') or (False, reason)"""
    rnd = rnd or draft_state(conn)["current_round"]
    try:
        _dry_run(conn, team_id, player_id, price, rnd)
        return True, ""
    except RuleError as e:
        return False, str(e)


def nominate(conn, team_id, player_id, opening_lakh=None):
    st = draft_state(conn)
    if st["status"] != "auction":
        raise RuleError("The auction is not running")
    if current_lot(conn):
        raise RuleError("A lot is already open - close it first")
    nom = next_nominator(conn)
    if nom != team_id:
        who = conn.execute("SELECT name FROM teams WHERE team_id = ?", (nom,)).fetchone()
        raise RuleError(f"It is not your turn to nominate - {who['name'] if who else 'nobody'} nominates now")
    p = conn.execute("SELECT * FROM v_available_players WHERE player_id = ?", (player_id,)).fetchone()
    if not p:
        raise RuleError("That player is not available (already sold / on the block / unknown id)")
    price = opening_lakh or p["base_price_lakh"]
    if price < p["base_price_lakh"]:
        raise RuleError(f"Opening price cannot be below the {p['tier']} base price of {cr(p['base_price_lakh'])}")
    with tx(conn):
        ok, why = can_acquire(conn, team_id, player_id, price, st["current_round"])
        if not ok:
            raise RuleError(why)
        cur = conn.execute("""INSERT INTO lots(round_no, player_id, nominated_by, base_price_lakh,
                                               current_bid_lakh, current_bidder) VALUES (?,?,?,?,?,?)""",
                           (st["current_round"], player_id, team_id, p["base_price_lakh"], price, team_id))
        conn.execute("INSERT INTO bids(lot_id, team_id, amount_lakh) VALUES (?,?,?)", (cur.lastrowid, team_id, price))
    return current_lot(conn)


def min_next_bid(conn):
    lot = current_lot(conn)
    return lot["current_bid_lakh"] + rule(conn, "bid_increment_lakh") if lot else None


def place_bid(conn, team_id, amount_lakh):
    lot = current_lot(conn)
    if not lot:
        raise RuleError("There is no open lot")
    if lot["current_bidder"] == team_id:
        raise RuleError("You already hold the highest bid")
    need = lot["current_bid_lakh"] + rule(conn, "bid_increment_lakh")
    if amount_lakh < need:
        raise RuleError(f"Minimum bid is {cr(need)}")
    with tx(conn):
        ok, why = can_acquire(conn, team_id, lot["player_id"], amount_lakh, lot["round_no"])
        if not ok:
            raise RuleError(why)
        conn.execute("INSERT INTO bids(lot_id, team_id, amount_lakh) VALUES (?,?,?)",
                     (lot["lot_id"], team_id, amount_lakh))
        conn.execute("UPDATE lots SET current_bid_lakh = ?, current_bidder = ? WHERE lot_id = ?",
                     (amount_lakh, team_id, lot["lot_id"]))
    return current_lot(conn)


def close_lot(conn):
    """Sell the open lot to the highest bidder."""
    lot = current_lot(conn)
    if not lot:
        raise RuleError("There is no open lot")
    with tx(conn):
        conn.execute("INSERT INTO squad(team_id, player_id, acquired_via, price_lakh, round_no) "
                     "VALUES (?,?, 'auction', ?, ?)",
                     (lot["current_bidder"], lot["player_id"], lot["current_bid_lakh"], lot["round_no"]))
        conn.execute("UPDATE lots SET status = 'sold', closed_at = datetime('now') WHERE lot_id = ?", (lot["lot_id"],))
        rnd_before = draft_state(conn)["current_round"]
        _advance_round(conn)
        after = draft_state(conn)
    return {"player": lot["player"], "team": lot["bidder"], "price_lakh": lot["current_bid_lakh"],
            "round": lot["round_no"], "new_round": after["current_round"] if after["current_round"] != rnd_before else None,
            "draft_completed": after["status"] == "completed"}


def pass_lot(conn, team_id):
    """'I won't go higher at this price.'  The team may come back in if the price rises."""
    lot = current_lot(conn)
    if not lot:
        raise RuleError("There is no open lot")
    with tx(conn):
        conn.execute("INSERT OR IGNORE INTO lot_passes(lot_id, team_id, at_bid_lakh) VALUES (?,?,?)",
                      (lot["lot_id"], team_id, lot["current_bid_lakh"]))
    return lot


def has_passed(conn, team_id, lot=None):
    lot = lot or current_lot(conn)
    if not lot:
        return False
    return conn.execute("SELECT 1 FROM lot_passes WHERE lot_id = ? AND team_id = ? AND at_bid_lakh = ?",
                        (lot["lot_id"], team_id, lot["current_bid_lakh"])).fetchone() is not None


def could_bid(conn, team_id, lot=None):
    """Could this team legally raise the open lot right now?"""
    lot = lot or current_lot(conn)
    if not lot or lot["current_bidder"] == team_id:
        return False
    ok, _ = can_acquire(conn, team_id, lot["player_id"], lot["current_bid_lakh"] + rule(conn, "bid_increment_lakh"),
                        lot["round_no"])
    return ok


def humans_to_act(conn, bots):
    """Human (non-bot) teams that could still bid on the open lot and have not passed at this price."""
    lot = current_lot(conn)
    if not lot:
        return []
    out = []
    for t in pending_teams(conn):
        if t in bots or t == lot["current_bidder"]:
            continue
        if not has_passed(conn, t, lot) and could_bid(conn, t, lot):
            out.append(t)
    return out


def can_close_lot(conn, account, bots=()):
    """
    Who may bring the hammer down:
      * the commissioner, always;
      * the team that nominated the lot;
      * a lot nominated by a BOT team closes by itself once every human team that could
        still bid has passed (see autoplay), so humans cannot snatch it early.
    """
    lot = current_lot(conn)
    if not lot:
        return False
    if account["role"] == "admin":
        return True
    if lot["nominated_by"] in bots:
        return False
    return lot["nominated_by"] == account["team_id"]


def lot_history(conn, limit=15):
    return rows(conn.execute("""SELECT l.round_no, c.name AS player, c.tier, t.name AS team, l.current_bid_lakh AS price_lakh
                                FROM lots l JOIN v_player_card c USING(player_id)
                                JOIN teams t ON t.team_id = l.current_bidder
                                WHERE l.status = 'sold' ORDER BY l.lot_id DESC LIMIT ?""", (limit,)))


def bid_log(conn, lot_id=None, limit=10):
    lot_id = lot_id or (current_lot(conn) or {}).get("lot_id")
    if not lot_id:
        return []
    return rows(conn.execute("""SELECT t.name AS team, b.amount_lakh, b.placed_at FROM bids b
                                JOIN teams t USING(team_id) WHERE b.lot_id = ?
                                ORDER BY b.bid_id DESC LIMIT ?""", (lot_id, limit)))


# --------------------------------------------------------------------------
# bots (so one person can play 1-2 teams and let the others run themselves)
# --------------------------------------------------------------------------
TIER_VALUE = {"Platinum": (1.0, 2.0), "Gold": (1.0, 1.9), "Silver": (1.0, 1.7), "Emerging": (1.0, 1.5)}
NOMINATION_WEIGHT = {"Platinum": 3, "Gold": 3, "Silver": 3, "Emerging": 1}


def _bot_nomination(conn, team_id, rng):
    pool = rows(conn.execute("SELECT * FROM v_available_players"))
    # weighted random order (Efraimidis-Spirakis); active players are 6x more likely
    def key(p):
        w = NOMINATION_WEIGHT[p["tier"]] * (6 if p["is_active"] else 1)
        return rng.random() ** (1.0 / w)
    pool.sort(key=key, reverse=True)
    rnd = draft_state(conn)["current_round"]
    for p in pool[:80]:
        ok, _ = can_acquire(conn, team_id, p["player_id"], p["base_price_lakh"], rnd)
        if ok:
            return p
    raise RuleError("Bot could not find a legal nomination")


def bot_valuation(lot, team_id, tier):
    """
    The most a bot team will pay for this lot. Fixed per (lot, team) so a bot does not change
    its mind every time the auction screen asks it to respond to a human bid.
    """
    lo, hi = TIER_VALUE[tier]
    r = random.Random(f"{lot['lot_id']}:{lot['player_id']}:{team_id}")
    return int(lot["base_price_lakh"] * r.uniform(lo, hi))


def _bot_bidding(conn, bots, rng):
    """Bots raise in turn (random order) until none of them wants to go higher."""
    lot = current_lot(conn)
    tier = conn.execute("SELECT tier FROM v_player_tier WHERE player_id = ?", (lot["player_id"],)).fetchone()[0]
    value = {t: bot_valuation(lot, t, tier) for t in bots}
    inc = rule(conn, "bid_increment_lakh")
    bids = 0
    while True:
        lot = current_lot(conn)
        order = list(bots)
        rng.shuffle(order)
        for t in order:
            amount = lot["current_bid_lakh"] + inc
            if t == lot["current_bidder"] or value[t] < amount:
                continue
            ok, _ = can_acquire(conn, t, lot["player_id"], amount, lot["round_no"])
            if ok:
                place_bid(conn, t, amount)
                bids += 1
                break
        else:
            return bids


def autoplay(conn, bots, rng=None, pause_for_humans=True, close_human_lots=False, max_lots=10_000):
    """
    Let the `bots` (set of team_ids) play until a human team has to act.  Returns text events.

      * bot's turn to nominate      -> the bot nominates
      * a lot is open               -> the bots bid against each other (and against humans)
      * lot nominated by a bot      -> if any human team could still bid and has not passed,
                                       STOP and wait for the humans (pause_for_humans=True);
                                       otherwise sell it
      * lot nominated by a human    -> wait for that human to close it (or close it when
                                       close_human_lots=True, used by the all-bot simulation)
    """
    rng = rng or random.Random()
    bots = set(bots)
    names = {t["team_id"]: t["name"] for t in all_teams(conn)}
    events = []
    for _ in range(max_lots):
        if draft_state(conn)["status"] != "auction":
            break
        lot = current_lot(conn)
        if lot is None:
            nom = next_nominator(conn)
            if nom is None or nom not in bots:
                break
            p = _bot_nomination(conn, nom, rng)
            nominate(conn, nom, p["player_id"])
            events.append(f"{names[nom]} nominates {p['name']} ({p['tier']}) at {cr(p['base_price_lakh'])}")
            continue
        if _bot_bidding(conn, bots, rng):
            lot = current_lot(conn)
            events.append(f"Bots bid on {lot['player']}: {lot['bidder']} leads at {cr(lot['current_bid_lakh'])}")
        lot = current_lot(conn)
        waiting = humans_to_act(conn, bots)
        if lot["nominated_by"] in bots:
            if pause_for_humans and waiting:
                events.append(f"{lot['player']} at {cr(lot['current_bid_lakh'])} - waiting for "
                              + ", ".join(names[t] for t in waiting) + " to bid or pass")
                break
        elif not close_human_lots:
            break                                   # the human nominator closes his own lot
        res = close_lot(conn)
        events.append(f"SOLD: {res['player']} -> {res['team']} for {cr(res['price_lakh'])}")
        if res["new_round"]:
            events.append(f"--- Round {res['new_round']} begins ---")
        if res["draft_completed"]:
            events.append("*** Draft complete ***")
    return events


# --------------------------------------------------------------------------
# "How it works": run SQL safely
# --------------------------------------------------------------------------
def db_path(conn):
    return conn.execute("PRAGMA database_list").fetchone()[2]


def run_select(conn, sql, params=(), limit=500):
    """
    Run ONE read-only query on a separate read-only connection.
    Returns (column_names, rows, truncated).  Any attempt to change data is refused by SQLite itself.
    """
    sql = sql.strip().rstrip(";").strip()
    if not sql:
        raise RuleError("Type a query first")
    ro = sqlite3.connect(f"file:{db_path(conn)}?mode=ro", uri=True, timeout=2)
    try:
        ro.execute("PRAGMA query_only = ON")
        try:
            cur = ro.execute(sql, params)
        except (sqlite3.Error, sqlite3.Warning) as e:
            raise RuleError(f"SQL error: {e}") from None
        if cur.description is None:
            raise RuleError("Only queries that return rows (SELECT ...) can be run here")
        cols = [d[0] for d in cur.description]
        data = cur.fetchmany(limit + 1)
        return cols, [tuple(r) for r in data[:limit]], len(data) > limit
    finally:
        ro.close()


def try_rule_break(conn, sql, params=()):
    """
    Attempt an illegal change inside a transaction that is ALWAYS rolled back.
    Returns (blocked, message): blocked=True and the database's own error text when a
    constraint or trigger refused it.
    """
    rw = sqlite3.connect(db_path(conn), timeout=2)
    rw.isolation_level = None
    try:
        rw.execute("PRAGMA foreign_keys = ON")
        rw.execute("BEGIN")
        try:
            for stmt in [x for x in sql.split(";") if x.strip()]:
                rw.execute(stmt, params)
        except sqlite3.IntegrityError as e:
            return True, str(e)
        except sqlite3.Error as e:
            return True, f"{type(e).__name__}: {e}"
        return False, "The database accepted it (nothing was saved - the change was rolled back)"
    finally:
        try:
            rw.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        rw.close()


def schema_objects(conn, kind=None):
    """Tables, views, triggers and indexes with their SQL, straight from sqlite_master."""
    q = ("SELECT type, name, tbl_name, sql FROM sqlite_master WHERE sql IS NOT NULL "
         "AND name NOT LIKE 'sqlite_%'")
    args = ()
    if kind:
        q += " AND type = ?"
        args = (kind,)
    return rows(conn.execute(q + " ORDER BY CASE type WHEN 'table' THEN 0 WHEN 'view' THEN 1 "
                                 "WHEN 'trigger' THEN 2 ELSE 3 END, name", args))


def table_counts(conn):
    out = []
    for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"):
        out.append({"table": r[0], "rows": conn.execute(f'SELECT COUNT(*) FROM "{r[0]}"').fetchone()[0]})
    return out


# --------------------------------------------------------------------------
# export
# --------------------------------------------------------------------------
def export_players_csv(conn, path, **filters):
    data = search_players(conn, **filters)
    cols = ["player_id", "name", "tier", "tier_basis", "rating", "bat_index", "bowl_index", "role", "matches",
            "innings", "runs", "balls_faced", "strike_rate", "batting_avg", "best_bat", "fifties", "hundreds",
            "fours", "sixes", "wickets", "balls_bowled", "economy", "bowling_avg", "bowling_sr", "best_bowl",
            "four_wkt_hauls", "five_wkt_hauls", "first_season", "last_season", "last_team", "base_price_lakh"]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols + ["former_names"])
        for r in data:
            w.writerow([r[c] for c in cols] + [" | ".join(r["former"])])
    return len(data)


def export_squads_csv(conn, path):
    data = rows(conn.execute("""SELECT team, player, tier, tier_basis, rating, role, runs, strike_rate, wickets,
                                       economy, acquired_via, price_lakh, round_no
                                FROM v_squad_detail ORDER BY team, acquired_via, round_no"""))
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["team", "player", "tier", "earned_by", "rating", "role", "runs", "strike_rate", "wickets",
                    "economy", "acquired_via", "price_cr", "round"])
        for r in data:
            w.writerow([r["team"], r["player"], r["tier"], r["tier_basis"], r["rating"], r["role"], r["runs"],
                        r["strike_rate"], r["wickets"], r["economy"], r["acquired_via"], r["price_lakh"] / 100,
                        r["round_no"] or ""])
    return len(data)
