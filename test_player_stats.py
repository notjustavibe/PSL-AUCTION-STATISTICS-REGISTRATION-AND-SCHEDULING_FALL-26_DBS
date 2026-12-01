"""Checks for the saved per-player season stats (season_player_stats table + CSV/JSON export).
Runs on a temporary copy of psl.db, so it is safe.      python test_player_stats.py"""
import csv, json, os, random, shutil, tempfile

import psl_engine as E
import season as S

HERE = os.path.dirname(os.path.abspath(__file__))
fails = 0


def check(name, ok, extra=""):
    global fails
    print(("  ok   " if ok else "  FAIL ") + name + ("" if ok else f"   {extra}"))
    fails += 0 if ok else 1


tmp = tempfile.mkdtemp()
dbp = os.path.join(tmp, "psl.db")
shutil.copy(os.path.join(HERE, "psl.db"), dbp)
c = E.connect(dbp)
E.reset_draft(c)
adm = E.authenticate(c, "admin", "admin@2027")
E.start_retention(c); E.start_auction(c)
E.autoplay(c, set(range(1, 9)), random.Random(5), pause_for_humans=False)
if E.draft_state(c)["status"] != "completed":
    E.finalize_draft(c)
S.create_schedule(c, adm, "2027-02-14", 2, 1)

r = S.export_season_stats(c, os.path.join(tmp, "out"))
check("nothing to save before the first match", r["players"] == 0 and r["csv"] is None)

S.play_all(c, adm, random.Random(3))
n = c.execute("SELECT COUNT(*) FROM season_player_stats").fetchone()[0]
check("stats table filled automatically while matches are played", n >= 88, n)
check("season label comes from the start date", c.execute("SELECT DISTINCT season FROM season_player_stats").fetchall()[0][0] == "2027")

# the saved numbers agree with the live views, player by player
bad = c.execute("""SELECT COUNT(*) FROM season_player_stats s JOIN v_season_batting v USING (player_id)
                   WHERE s.runs <> v.runs OR s.balls_faced <> v.balls OR s.fours <> v.fours OR s.sixes <> v.sixes
                      OR s.highest_score <> v.best OR s.fifties <> v.fifties""").fetchone()[0]
check("saved batting numbers match v_season_batting", bad == 0, bad)
bad = c.execute("""SELECT COUNT(*) FROM season_player_stats s JOIN v_season_bowling v USING (player_id)
                   WHERE s.wickets <> v.wickets OR s.runs_conceded <> v.runs OR s.balls_bowled <> v.balls
                      OR IFNULL(s.economy, -1) <> IFNULL(v.economy, -1)""").fetchone()[0]
check("saved bowling numbers match v_season_bowling", bad == 0, bad)
tot_runs = c.execute("SELECT SUM(runs) FROM season_player_stats").fetchone()[0]
check("team totals add up (saved runs = scorecard runs)", tot_runs == c.execute("SELECT SUM(runs) FROM match_batting").fetchone()[0])
check("saved wickets = scorecard wickets", c.execute("SELECT SUM(wickets) FROM season_player_stats").fetchone()[0]
      == c.execute("SELECT SUM(wickets) FROM match_bowling").fetchone()[0])

r = S.export_season_stats(c, os.path.join(tmp, "out"))
check("export writes a CSV and a JSON file", os.path.exists(r["csv"]) and os.path.exists(r["json"]), r)
with open(r["csv"], encoding="utf-8-sig") as fh:
    rows = list(csv.DictReader(fh))
check("CSV has one row per saved player/team", len(rows) == n == r["players"], (len(rows), n))
js = json.load(open(r["json"], encoding="utf-8"))
check("JSON is grouped into the 8 teams", len(js["teams"]) == 8 and sum(len(v) for v in js["teams"].values()) == n)

# saving again does not duplicate; reset clears the saved season
S.save_season_stats(c)
check("saving twice does not duplicate rows", c.execute("SELECT COUNT(*) FROM season_player_stats").fetchone()[0] == n)
S.reset_season(c, adm)
check("resetting the season clears the saved stats", c.execute("SELECT COUNT(*) FROM season_player_stats").fetchone()[0] == 0)

# a database made before this feature (no table) still works
c.execute("DROP TABLE season_player_stats")
S.create_schedule(c, adm, "2027-02-14", 2, 1)
S.play_all(c, adm, random.Random(4), stop_before_final=True)
check("old databases get the table on first use", c.execute("SELECT COUNT(*) FROM season_player_stats").fetchone()[0] >= 88)

print(f"\n{'ALL PASSED' if not fails else str(fails) + ' FAILED'}")
raise SystemExit(1 if fails else 0)
