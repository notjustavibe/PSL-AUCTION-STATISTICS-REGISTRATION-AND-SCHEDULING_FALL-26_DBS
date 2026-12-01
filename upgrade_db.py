"""
Upgrade an existing psl.db to the current schema WITHOUT the raw match files.

    python upgrade_db.py [old.db] [--out psl.db]

Keeps: every player (including new entries you registered), career stats, season rows,
team names, login accounts and passwords, rename history, rule values.
Adds: whole-T20-career stats from data/t20_career_cricinfo.json (ESPNcricinfo) for the
players it names, unless the admin has already entered numbers for them.
Resets: the draft (squads, lots, bids) back to the setup phase, because the tiers are
now worked out differently.

Stats that need match-by-match data (best bowling figures, 4/5-wicket hauls, not-out best
scores, ducks) cannot be derived from career totals. They stay empty until you rebuild with
    python load_data.py <folder_with_json_files>
"""
import argparse, os, shutil, sqlite3, tempfile

from load_data import HERE, RULES, T20_FILE, seed_config

KEEP_STATS = ["player_id", "matches", "innings", "not_outs", "runs", "balls_faced", "fours", "sixes", "fifties",
              "hundreds", "high_score", "strike_rate", "batting_avg", "wickets", "balls_bowled", "runs_conceded",
              "economy", "first_season", "last_season", "last_match_year", "last_team_id"]


def upgrade(old_path, new_path):
    tmp = tempfile.mktemp(suffix=".db")
    old = sqlite3.connect(old_path)
    old.row_factory = sqlite3.Row
    con = sqlite3.connect(tmp)
    con.execute("PRAGMA foreign_keys = ON")
    with open(os.path.join(HERE, "schema.sql"), encoding="utf-8") as f:
        con.executescript(f.read())
    seed_config(con)
    # keep rule values the commissioner may have edited
    for r in old.execute("SELECT key, value FROM rules"):
        con.execute("UPDATE rules SET value = ? WHERE key = ?", (r["value"], r["key"]))
    budget = con.execute("SELECT value FROM rules WHERE key = 'budget_lakh'").fetchone()[0]

    def copy(table, cols, src_table=None):
        data = old.execute(f"SELECT {', '.join(cols)} FROM {src_table or table}").fetchall()
        con.executemany(f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                        [tuple(r) for r in data])
        return len(data)

    for r in old.execute("SELECT team_id, name, short_code FROM teams"):
        con.execute("INSERT INTO teams VALUES (?,?,?,?)", (r["team_id"], r["name"], r["short_code"], budget))
    copy("accounts", ["account_id", "username", "role", "team_id", "salt", "pw_hash"])
    con.execute("INSERT INTO draft_state VALUES (1, ?, 'setup', 0)",
                (old.execute("SELECT season_label FROM draft_state").fetchone()[0],))
    n_players = copy("players", ["player_id", "source_id", "name", "is_new_entry", "role", "batting_style",
                                 "bowling_style", "birth_year", "city", "registered_by_team", "created_at"])
    copy("player_name_history", ["history_id", "player_id", "old_name", "new_name", "changed_by", "changed_at"])
    copy("team_name_history", ["history_id", "team_id", "old_name", "new_name", "changed_by", "changed_at"])
    copy("player_stats", KEEP_STATS)
    copy("player_seasons", ["player_id", "season", "team_id", "matches", "runs", "balls", "wickets"])
    con.execute("INSERT INTO rating_refresh_log (reason) VALUES ('upgraded from an older database')")
    con.commit()
    # T20 careers: keep what the admin typed in, then add the shipped ESPNcricinfo file for the rest
    if old.execute("SELECT 1 FROM sqlite_master WHERE name = 't20_career_stats'").fetchone():
        cols = [r[1] for r in old.execute("PRAGMA table_info(t20_career_stats)")]
        copy("t20_career_stats", cols)
    con.commit()
    if os.path.exists(T20_FILE):
        con.close()
        import psl_engine
        c2 = psl_engine.connect(tmp)
        psl_engine.import_t20_file(c2, T20_FILE)
        c2.close()
    else:
        con.close()
    old.close()
    shutil.move(tmp, new_path)
    return n_players


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("old", nargs="?", default=os.path.join(HERE, "psl.db"))
    ap.add_argument("--out", default=None, help="where to write the upgraded database (default: replace OLD, "
                                                 "after saving a copy as psl_backup.db)")
    a = ap.parse_args()
    out = a.out or a.old
    if out == a.old:
        backup = os.path.join(os.path.dirname(os.path.abspath(a.old)), "psl_backup.db")
        shutil.copy(a.old, backup)
        print(f"Backup of the old database: {backup}")
    n = upgrade(a.old, out)
    con = sqlite3.connect(out)
    print(f"Upgraded {n} players into {out}")
    for t, c in con.execute("SELECT tier, COUNT(*) FROM v_player_card GROUP BY tier ORDER BY MIN(tier_rank)"):
        print(f"  {t:9s} {c}")
