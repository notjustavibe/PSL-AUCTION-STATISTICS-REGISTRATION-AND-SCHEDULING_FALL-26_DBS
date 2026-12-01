"""
The PSL 2027 season, after the draft: team ratings, the schedule, playing XIs, a ball-by-ball
match simulator, injuries with same-tier replacements, the points table, the final and the trophy.

The rules live in the database (schema.sql section 11): at most two matches a day and one a team
(UNIQUE (match_date, slot) + trigger), XIs of fit squad players only, a replacement from the
injured player's own tier, results written once.  This module is the engine on top.
"""
import csv
import datetime as dt
import json
import math
import os
import random

import psl_engine as E
from psl_engine import RuleError, rows, tx, set_actor

VENUES = {"ISL": "Rawalpindi Cricket Stadium", "KAR": "National Bank Stadium, Karachi",
          "LHR": "Gaddafi Stadium, Lahore", "MUL": "Multan Cricket Stadium",
          "PES": "Arbab Niaz Stadium, Peshawar", "QUE": "Bugti Stadium, Quetta",
          "HYD": "Niaz Stadium, Hyderabad", "RWP": "Rawalpindi Cricket Stadium"}
FINAL_VENUE = "Gaddafi Stadium, Lahore"
SLOT_TIME = {1: "3:00 pm", 2: "8:00 pm"}
INJURY_CHANCE = 0.12                 # chance that a match produces an injury
INJURIES = ["hamstring strain", "side strain", "fractured finger", "ankle sprain", "back spasm",
            "concussion (substitute rules)", "torn calf muscle", "shoulder injury"]


# --------------------------------------------------------------------------
# state & ratings
# --------------------------------------------------------------------------
def state(conn):
    d = dict(conn.execute("SELECT * FROM season WHERE id = 1").fetchone())
    d["draft_done"] = E.draft_state(conn)["status"] == "completed"
    n = conn.execute("SELECT COUNT(*), SUM(status = 'played') FROM fixtures").fetchone()
    d["fixtures"], d["played"] = n[0], n[1] or 0
    d["champion"] = (conn.execute("SELECT name FROM teams WHERE team_id = ?", (d["champion_id"],)).fetchone()[0]
                     if d["champion_id"] else None)
    return d


def team_ratings(conn):
    """Average rating of every team (fit players), best by the strongest possible XI."""
    return rows(conn.execute("SELECT * FROM v_team_rating ORDER BY best_xi_rating DESC, avg_rating DESC"))


def _require(account, team_id=None):
    if account["role"] == "admin":
        return
    if team_id is None or account.get("team_id") != team_id:
        raise RuleError("Only the commissioner (admin) or that team can do this")


# --------------------------------------------------------------------------
# the schedule
# --------------------------------------------------------------------------
def round_robin(team_ids, legs=1):
    """Circle method: every team meets every other team once per leg, one round = n/2 matches."""
    ids = list(team_ids)
    if len(ids) % 2:
        ids.append(None)
    n = len(ids)
    rounds = []
    for r in range(n - 1):
        pairs = []
        for i in range(n // 2):
            a, b = ids[i], ids[n - 1 - i]
            if a is not None and b is not None:
                pairs.append((a, b) if (r + i) % 2 == 0 else (b, a))
        rounds.append(pairs)
        ids = [ids[0]] + [ids[-1]] + ids[1:-1]
    if legs == 2:
        rounds += [[(b, a) for a, b in rnd] for rnd in rounds]
    return rounds


def lay_out(rounds, start, max_per_day):
    """Put matches on days: at most max_per_day a day and never one team twice on a day."""
    queue = [m for rnd in rounds for m in rnd]
    day, out = start, []
    while queue:
        today, busy = [], set()
        for m in list(queue):
            if len(today) == max_per_day:
                break
            if m[0] in busy or m[1] in busy:
                continue
            today.append(m); busy.update(m); queue.remove(m)
        for slot, (h, a) in enumerate(today, start=1):
            out.append((day, slot, h, a))
        day += dt.timedelta(days=1)
    return out


def create_schedule(conn, account, start_date, max_per_day=2, legs=1):
    _require(account)
    if E.draft_state(conn)["status"] != "completed":
        raise RuleError("The squads are not final yet: finish the draft first")
    if state(conn)["status"] != "not_started":
        raise RuleError("A schedule already exists (reset the season to make a new one)")
    try:
        start = dt.date.fromisoformat(str(start_date).strip())
    except ValueError:
        raise RuleError("Start date must look like 2027-02-14") from None
    max_per_day, legs = int(max_per_day), int(legs)
    if max_per_day not in (1, 2):
        raise RuleError("At most 2 matches a day")
    if legs not in (1, 2):
        raise RuleError("Each pair of teams meets once or twice")
    teams = {r[0]: r[1] for r in conn.execute("SELECT team_id, short_code FROM teams ORDER BY team_id")}
    for tid in teams:
        fit = conn.execute("SELECT COUNT(*) FROM squad WHERE team_id = ? AND status = 'fit'", (tid,)).fetchone()[0]
        if fit < 11:
            raise RuleError("Every team needs at least 11 players")
    plan = lay_out(round_robin(sorted(teams), legs), start, max_per_day)
    with tx(conn):
        set_actor(conn, account["username"])
        conn.execute("UPDATE season SET status = 'league', start_date = ?, max_per_day = ?, legs = ?",
                     (start.isoformat(), max_per_day, legs))
        for no, (day, slot, h, a) in enumerate(plan, start=1):
            conn.execute("""INSERT INTO fixtures (match_no, stage, match_date, slot, home_id, away_id, venue)
                            VALUES (?, 'league', ?, ?, ?, ?, ?)""",
                         (no, day.isoformat(), slot, h, a, VENUES.get(teams[h], FINAL_VENUE)))
    return len(plan)


def reset_season(conn, account):
    """Throw the season away (fixtures, scorecards, injuries). Replacements leave the squads, the injured come back."""
    _require(account)
    with tx(conn):
        conn.execute("DELETE FROM playing_xi")
        conn.execute("DELETE FROM match_batting")
        conn.execute("DELETE FROM match_bowling")
        ensure_stats_table(conn)
        conn.execute("DELETE FROM season_player_stats WHERE season = ?", (season_label(conn),))
        conn.execute("UPDATE squad SET status = 'fit'")
        reps = [r[0] for r in conn.execute("SELECT replacement_id FROM injuries WHERE replacement_id IS NOT NULL")]
        conn.execute("DELETE FROM injuries")
        if reps:
            _drop_replacements(conn)
        conn.execute("DELETE FROM fixtures")
        conn.execute("UPDATE season SET status = 'not_started', start_date = NULL, max_per_day = NULL, legs = NULL, "
                     "champion_id = NULL, finished_at = NULL")


def _drop_replacements(conn):
    # trg_squad_no_delete forbids releasing players after retention; a season reset is the one exception
    sql = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'trg_squad_no_delete'").fetchone()[0]
    conn.execute("DROP TRIGGER trg_squad_no_delete")
    try:
        conn.execute("DELETE FROM squad WHERE acquired_via = 'replacement'")
    finally:
        conn.execute(sql)


def fixtures(conn, team_id=None):
    q = """SELECT f.*, h.name AS home, h.short_code AS home_code, a.name AS away, a.short_code AS away_code,
                  w.name AS winner, p.name AS potm,
                  (SELECT COUNT(*) FROM playing_xi x WHERE x.match_id = f.match_id AND x.team_id = f.home_id) AS home_xi,
                  (SELECT COUNT(*) FROM playing_xi x WHERE x.match_id = f.match_id AND x.team_id = f.away_id) AS away_xi
           FROM fixtures f JOIN teams h ON h.team_id = f.home_id JOIN teams a ON a.team_id = f.away_id
           LEFT JOIN teams w ON w.team_id = f.winner_id LEFT JOIN players p ON p.player_id = f.potm_id"""
    args = ()
    if team_id:
        q += " WHERE ? IN (f.home_id, f.away_id)"
        args = (team_id,)
    return rows(conn.execute(q + " ORDER BY f.match_no", args))


def fixture(conn, match_id):
    r = [f for f in fixtures(conn) if f["match_id"] == match_id]
    if not r:
        raise RuleError("No such match")
    return r[0]


def next_match(conn):
    r = conn.execute("SELECT match_id FROM fixtures WHERE status = 'scheduled' ORDER BY match_no LIMIT 1").fetchone()
    return fixture(conn, r[0]) if r else None


def score_text(runs, wkts, balls):
    if runs is None:
        return "-"
    return f"{runs}/{wkts} ({balls // 6}.{balls % 6})" if wkts < 10 else f"{runs} all out ({balls // 6}.{balls % 6})"


# --------------------------------------------------------------------------
# playing XI
# --------------------------------------------------------------------------
def fit_squad(conn, team_id):
    return rows(conn.execute("""SELECT q.player_id, ps.name, ps.role, ps.tier, ROUND(ps.strength, 1) AS strength,
                                       ROUND(ps.bat_skill, 1) AS bat_skill, ROUND(ps.bowl_skill, 1) AS bowl_skill,
                                       ps.experience, q.acquired_via
                                FROM squad q JOIN v_player_strength ps USING (player_id)
                                WHERE q.team_id = ? AND q.status = 'fit'
                                ORDER BY ps.strength DESC""", (team_id,)))


def batting_order(players):
    """Keepers and batters by batting skill first, then all-rounders, then bowlers."""
    rank = {"Wicketkeeper": 0, "Batter": 0, "All-rounder": 1, "Bowler": 2}
    return sorted(players, key=lambda p: (rank.get(p["role"], 1), -p["bat_skill"]))


def auto_xi(conn, team_id):
    """Best XI: a wicketkeeper, at least five bowling options, then the strongest players left."""
    sq = fit_squad(conn, team_id)
    if len(sq) < 11:
        raise RuleError(f"Only {len(sq)} fit players: sign a replacement first")
    xi = []
    keepers = [p for p in sq if p["role"] == "Wicketkeeper"]
    if keepers:
        xi.append(max(keepers, key=lambda p: p["strength"]))
    bowlers = sorted((p for p in sq if p not in xi), key=lambda p: -p["bowl_skill"])
    for p in bowlers:
        if sum(1 for x in xi if x["bowl_skill"] >= 30) >= 5:
            break
        xi.append(p)
    for p in sq:
        if len(xi) == 11:
            break
        if p not in xi:
            xi.append(p)
    return [p["player_id"] for p in batting_order(xi[:11])]


def get_xi(conn, match_id, team_id):
    return rows(conn.execute("""SELECT x.bat_order, x.player_id, ps.name, ps.role, ps.tier,
                                       ROUND(ps.strength, 1) AS strength, ROUND(ps.bat_skill, 1) AS bat_skill,
                                       ROUND(ps.bowl_skill, 1) AS bowl_skill, ps.experience
                                FROM playing_xi x JOIN v_player_strength ps USING (player_id)
                                WHERE x.match_id = ? AND x.team_id = ? ORDER BY x.bat_order""", (match_id, team_id)))


def confirm_xi(conn, account, match_id, team_id, player_ids):
    """Confirm (or change) a team's XI for a match.  player_ids in batting order, exactly 11."""
    _require(account, team_id)
    ids = [int(p) for p in player_ids]
    if len(ids) != 11:
        raise RuleError(f"Pick exactly 11 players (you have {len(ids)})")
    if len(set(ids)) != 11:
        raise RuleError("The same player is in the XI twice")
    f = fixture(conn, match_id)
    if f["status"] != "scheduled":
        raise RuleError("This match has already been played")
    with tx(conn):
        set_actor(conn, account["username"])
        conn.execute("DELETE FROM playing_xi WHERE match_id = ? AND team_id = ?", (match_id, team_id))
        for n, pid in enumerate(ids, start=1):
            conn.execute("INSERT INTO playing_xi (match_id, team_id, player_id, bat_order) VALUES (?,?,?,?)",
                         (match_id, team_id, pid, n))


# --------------------------------------------------------------------------
# the simulator
# --------------------------------------------------------------------------
# chance of each outcome per legal ball, by phase: powerplay / middle / death
BASE = {
    "pp":     {0: .38, 1: .31, 2: .06, 3: .005, 4: .155, 6: .050, "W": .034},
    "middle": {0: .31, 1: .44, 2: .085, 3: .005, 4: .085, 6: .048, "W": .031},
    "death":  {0: .26, 1: .33, 2: .085, 3: .005, 4: .14, 6: .100, "W": .058},
}
WICKET_KINDS = [("caught", .58), ("bowled", .19), ("lbw", .12), ("run out", .07), ("stumped", .04)]


def experience_bonus(matches):
    """Up to +8 skill points for a long career: 50 T20s ~ +5, 300+ ~ +8."""
    return min(8.0, 3.0 * math.log(1 + matches / 10))


def ball_probs(bat, bowl, phase, pressure=1.0):
    d = (bat - bowl) / 50.0
    p = dict(BASE[phase])
    p[4] *= math.exp(0.45 * d) * pressure
    p[6] *= math.exp(0.60 * d) * pressure
    p["W"] *= math.exp(-0.55 * d) * (1 + (pressure - 1) * 1.4)
    p[0] *= math.exp(-0.20 * d)
    tot = sum(p.values())
    return {k: v / tot for k, v in p.items()}


def _pick(rng, weights):
    x, acc = rng.random() * sum(w for _, w in weights), 0.0
    for k, w in weights:
        acc += w
        if x <= acc:
            return k
    return weights[-1][0]


def simulate_innings(rng, batting, bowling, target=None):
    """batting / bowling: list of player dicts with bat/bowl skill (experience included) in batting order.
    Returns runs, wickets, balls, per-batter and per-bowler lines."""
    bat = {p["player_id"]: dict(p, runs=0, balls=0, fours=0, sixes=0, batted=0, is_out=0, how_out=None)
           for p in batting}
    order = [p["player_id"] for p in batting]
    pool = sorted(bowling, key=lambda p: -p["bowl"])
    attack = [p for p in pool if p["bowl_skill"] >= 25][:6]
    for p in pool:                                      # need at least five bowlers for 20 overs
        if len(attack) >= 5:
            break
        if p not in attack:
            attack.append(p)
    bowl = {p["player_id"]: dict(p, b_balls=0, b_runs=0, b_wkts=0) for p in attack}
    keeper = next((p for p in bowling if p["role"] == "Wicketkeeper"), bowling[0])
    striker, non_striker, nxt = order[0], order[1], 2
    bat[striker]["batted"] = bat[non_striker]["batted"] = 1
    runs = wkts = balls = 0
    last_bowler = None
    for over in range(20):
        phase = "pp" if over < 6 else ("death" if over >= 15 else "middle")
        options = [b for b in bowl.values() if b["b_balls"] <= 18 and b["player_id"] != last_bowler]
        if not options:                                  # quotas used up: bring on a part-timer
            spare = next(p for p in pool if p["player_id"] not in bowl)
            bowl[spare["player_id"]] = dict(spare, b_balls=0, b_runs=0, b_wkts=0)
            options = [bowl[spare["player_id"]]]
        weights = [(b["player_id"], (b["bowl"] + 5) ** (2.2 if phase == "death" else 1.6)) for b in options]
        bw = bowl[_pick(rng, weights)]
        legal = 0
        while legal < 6:
            if rng.random() < 0.035:                     # wide / no-ball: one run, ball again
                runs += 1; bw["b_runs"] += 1
                if target and runs >= target:
                    break
                continue
            pressure = 1.0
            if target:
                need, left = target - runs, 120 - balls
                rrr = need * 6 / max(1, left)
                pressure = 1.0 + max(-0.25, min(0.6, (rrr - 8.5) / 10))
            s = bat[striker]
            o = _pick(rng, list(ball_probs(s["bat"], bw["bowl"], phase, pressure).items()))
            legal += 1; balls += 1; s["balls"] += 1; bw["b_balls"] += 1
            if o == "W":
                kind = _pick(rng, WICKET_KINDS)
                fielder = rng.choice([p for p in bowling if p["player_id"] != bw["player_id"]])["name"]
                s["is_out"] = 1
                s["how_out"] = {"caught": f"c {fielder} b {bw['name']}", "bowled": f"b {bw['name']}",
                                "lbw": f"lbw b {bw['name']}", "run out": f"run out ({fielder})",
                                "stumped": f"st {keeper['name']} b {bw['name']}"}[kind]
                if kind != "run out":
                    bw["b_wkts"] += 1
                wkts += 1
                if wkts == 10 or nxt >= len(order):
                    break
                striker = order[nxt]; nxt += 1
                bat[striker]["batted"] = 1
            else:
                runs += o; s["runs"] += o; bw["b_runs"] += o
                s["fours"] += o == 4; s["sixes"] += o == 6
                if o in (1, 3):
                    striker, non_striker = non_striker, striker
            if target and runs >= target:
                break
        last_bowler = bw["player_id"]
        if wkts == 10 or (target and runs >= target):
            break
        striker, non_striker = non_striker, striker      # change of ends
    return {"runs": runs, "wkts": wkts, "balls": balls, "batting": [bat[p] for p in order],
            "bowling": [b for b in bowl.values() if b["b_balls"] > 0]}


def _players_for_sim(conn, match_id, team_id):
    xi = get_xi(conn, match_id, team_id)
    for p in xi:
        bonus = experience_bonus(p["experience"])
        p["bat"] = max(4.0, p["bat_skill"] + bonus)
        p["bowl"] = max(4.0, p["bowl_skill"] + bonus)
    return xi


def simulate_match(conn, account, match_id, rng=None, auto_teams=()):
    """Play one match ball by ball.  Teams in auto_teams (bot teams) get their XI picked automatically.
    Writes the scorecard, updates the points table and season stats (views), may injure a player,
    sets up the final when the league is over, and crowns the champion after the final."""
    _require(account)
    rng = rng or random.Random()
    f = fixture(conn, match_id)
    if f["status"] != "scheduled":
        raise RuleError("This match has already been played")
    nm = next_match(conn)
    if nm and nm["match_id"] != match_id:
        raise RuleError(f"Play the matches in order: match {nm['match_no']} is next")
    for side in ("home", "away"):
        tid = f[f"{side}_id"]
        if f[f"{side}_xi"] != 11:
            if tid in auto_teams:
                confirm_xi(conn, account, match_id, tid, auto_xi(conn, tid))
            else:
                raise RuleError(f"{f[side]} has not confirmed its playing XI yet")
    with tx(conn):
        set_actor(conn, account["username"])
        home, away = _players_for_sim(conn, match_id, f["home_id"]), _players_for_sim(conn, match_id, f["away_id"])
        toss = rng.choice([f["home_id"], f["away_id"]])
        bat_first = toss if rng.random() < 0.38 else (f["away_id"] if toss == f["home_id"] else f["home_id"])
        first, second = (home, away) if bat_first == f["home_id"] else (away, home)
        first_id = bat_first
        second_id = f["away_id"] if bat_first == f["home_id"] else f["home_id"]
        i1 = simulate_innings(rng, first, second)
        i2 = simulate_innings(rng, second, first, target=i1["runs"] + 1)
        names = {f["home_id"]: f["home"], f["away_id"]: f["away"]}
        if i2["runs"] > i1["runs"]:
            winner = second_id
            left = 120 - i2["balls"]
            text = f"{names[winner]} won by {10 - i2['wkts']} wicket{'s' if i2['wkts'] != 9 else ''}" + \
                   (f" ({left} ball{'s' if left != 1 else ''} left)" if left else "")
        elif i2["runs"] < i1["runs"]:
            winner = first_id
            text = f"{names[winner]} won by {i1['runs'] - i2['runs']} run{'s' if i1['runs'] - i2['runs'] != 1 else ''}"
        else:
            s1 = sum(p["bat"] + p["bowl"] for p in first) * rng.uniform(0.8, 1.2)
            s2 = sum(p["bat"] + p["bowl"] for p in second) * rng.uniform(0.8, 1.2)
            winner = first_id if s1 >= s2 else second_id
            text = f"Match tied - {names[winner]} won the Super Over"
        # scorecard rows
        for inn, tid in ((i1, first_id), (i2, second_id)):
            for n, b in enumerate(inn["batting"], start=1):
                conn.execute("""INSERT INTO match_batting (match_id, player_id, team_id, bat_order, runs, balls, fours,
                                sixes, batted, is_out, how_out) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                             (match_id, b["player_id"], tid, n, b["runs"], b["balls"], b["fours"], b["sixes"],
                              b["batted"], b["is_out"], b["how_out"] or ("not out" if b["batted"] else None)))
            opp = second_id if tid == first_id else first_id
            for w in inn["bowling"]:
                conn.execute("INSERT INTO match_bowling (match_id, player_id, team_id, balls, runs, wickets) "
                             "VALUES (?,?,?,?,?,?)", (match_id, w["player_id"], opp, w["b_balls"], w["b_runs"], w["b_wkts"]))
        # player of the match: runs, quick scoring, wickets, on the winning side counts more
        impact = {}
        for inn, tid in ((i1, first_id), (i2, second_id)):
            for b in inn["batting"]:
                impact[b["player_id"]] = impact.get(b["player_id"], 0) + b["runs"] + max(0, b["runs"] - b["balls"]) * 0.5
            for w in inn["bowling"]:
                impact[w["player_id"]] = impact.get(w["player_id"], 0) + 22 * w["b_wkts"] + max(0, w["b_balls"] * 1.4 - w["b_runs"])
        win_side = {p["player_id"] for p in (first if winner == first_id else second)}
        potm = max(impact, key=lambda pid: impact[pid] * (1.25 if pid in win_side else 1.0))
        h = i1 if first_id == f["home_id"] else i2
        a = i2 if first_id == f["home_id"] else i1
        conn.execute("""UPDATE fixtures SET status = 'played', toss_winner_id = ?, bat_first_id = ?,
                        home_runs = ?, home_wkts = ?, home_balls = ?, away_runs = ?, away_wkts = ?, away_balls = ?,
                        winner_id = ?, result_text = ?, potm_id = ?, played_at = datetime('now')
                        WHERE match_id = ?""",
                     (toss, bat_first, h["runs"], h["wkts"], h["balls"], a["runs"], a["wkts"], a["balls"],
                      winner, text, potm, match_id))
        injury = None
        if f["stage"] == "league" and rng.random() < INJURY_CHANCE:
            victim = rng.choice(home + away)
            tid = f["home_id"] if victim in home else f["away_id"]
            tier = conn.execute("SELECT tier FROM v_player_tier WHERE player_id = ?", (victim["player_id"],)).fetchone()[0]
            note = f"{rng.choice(INJURIES)} in match {f['match_no']}"
            conn.execute("INSERT INTO injuries (team_id, player_id, match_id, tier, note, reported_by) "
                         "VALUES (?,?,?,?,?, 'match report')", (tid, victim["player_id"], match_id, tier, note))
            injury = {"player": victim["name"], "team": names[tid], "note": note, "team_id": tid}
        stage_news = _after_match(conn, f)
        save_season_stats(conn)                      # keep the saved per-player stats up to date
    for tid in auto_teams:                          # bot teams sign their replacements straight away
        for inj in pending_injuries(conn, tid):
            opts = replacement_options(conn, inj["injury_id"])
            if opts:
                sign_replacement(conn, account, inj["injury_id"], opts[0]["player_id"])
    return {"match_id": match_id, "result": text, "winner_id": winner, "injury": injury, "news": stage_news,
            "potm": conn.execute("SELECT name FROM players WHERE player_id = ?", (potm,)).fetchone()[0]}


def _after_match(conn, f):
    """League over -> schedule the final between the top two.  Final played -> champion."""
    if f["stage"] == "final":
        champ = conn.execute("SELECT winner_id FROM fixtures WHERE match_id = ?", (f["match_id"],)).fetchone()[0]
        conn.execute("UPDATE season SET status = 'finished', champion_id = ?, finished_at = datetime('now')", (champ,))
        return "champion"
    left = conn.execute("SELECT COUNT(*) FROM fixtures WHERE stage = 'league' AND status = 'scheduled'").fetchone()[0]
    if left:
        return None
    top = points_table(conn)[:2]
    last = conn.execute("SELECT MAX(match_date), MAX(match_no) FROM fixtures").fetchone()
    day = (dt.date.fromisoformat(last[0]) + dt.timedelta(days=2)).isoformat()
    conn.execute("""INSERT INTO fixtures (match_no, stage, match_date, slot, home_id, away_id, venue)
                    VALUES (?, 'final', ?, 1, ?, ?, ?)""", (last[1] + 1, day, top[0]["team_id"], top[1]["team_id"], FINAL_VENUE))
    conn.execute("UPDATE season SET status = 'final'")
    return "final"


# --------------------------------------------------------------------------
# saved player stats (per player, per team) - database table + CSV / JSON files
# --------------------------------------------------------------------------
STATS_DDL = """CREATE TABLE IF NOT EXISTS season_player_stats (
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
);"""


def ensure_stats_table(conn):
    """Older psl.db files do not have the table yet: create it on first use."""
    conn.execute(STATS_DDL)


def season_label(conn):
    start = conn.execute("SELECT start_date FROM season WHERE id = 1").fetchone()[0]
    return (start or "2027")[:4]


def save_season_stats(conn):
    """Rebuild the saved stats of the current season from the scorecards (match_batting / match_bowling).
    One row per player per team, so a player who moves team keeps a row for each.  Safe to call any time."""
    ensure_stats_table(conn)
    label = season_label(conn)
    conn.execute("DELETE FROM season_player_stats WHERE season = ?", (label,))
    conn.execute("""
        INSERT INTO season_player_stats
            (season, player_id, team_id, player_name, team_name, matches, bat_innings, runs, balls_faced, fours, sixes,
             not_outs, highest_score, fifties, hundreds, ducks, bat_average, strike_rate,
             balls_bowled, runs_conceded, wickets, best_bowling, four_wkt, five_wkt, economy, bowl_average)
        WITH keys AS (SELECT player_id, team_id FROM match_batting UNION SELECT player_id, team_id FROM match_bowling),
        bat AS (SELECT player_id, team_id, COUNT(*) AS m, SUM(batted) AS inn, SUM(runs) AS runs, SUM(balls) AS balls,
                       SUM(fours) AS fours, SUM(sixes) AS sixes, SUM(is_out) AS outs, MAX(runs) AS best,
                       SUM(runs >= 50 AND runs < 100) AS fifties, SUM(runs >= 100) AS hundreds,
                       SUM(batted = 1 AND is_out = 1 AND runs = 0) AS ducks
                FROM match_batting GROUP BY player_id, team_id),
        bowl AS (SELECT player_id, team_id, COUNT(*) AS m, SUM(balls) AS balls, SUM(runs) AS runs, SUM(wickets) AS wkts,
                        SUM(wickets >= 4) AS w4, SUM(wickets >= 5) AS w5
                 FROM match_bowling GROUP BY player_id, team_id)
        SELECT ?, k.player_id, k.team_id, p.name, t.name,
               MAX(COALESCE(bat.m, 0), COALESCE(bowl.m, 0)),
               COALESCE(bat.inn, 0), COALESCE(bat.runs, 0), COALESCE(bat.balls, 0), COALESCE(bat.fours, 0),
               COALESCE(bat.sixes, 0), COALESCE(bat.inn - bat.outs, 0), COALESCE(bat.best, 0),
               COALESCE(bat.fifties, 0), COALESCE(bat.hundreds, 0), COALESCE(bat.ducks, 0),
               ROUND(bat.runs * 1.0 / NULLIF(bat.outs, 0), 2), ROUND(bat.runs * 100.0 / NULLIF(bat.balls, 0), 2),
               COALESCE(bowl.balls, 0), COALESCE(bowl.runs, 0), COALESCE(bowl.wkts, 0),
               (SELECT w2.wickets || '/' || w2.runs FROM match_bowling w2
                 WHERE w2.player_id = k.player_id AND w2.team_id = k.team_id
                 ORDER BY w2.wickets DESC, w2.runs LIMIT 1),
               COALESCE(bowl.w4, 0), COALESCE(bowl.w5, 0),
               ROUND(bowl.runs * 6.0 / NULLIF(bowl.balls, 0), 2), ROUND(bowl.runs * 1.0 / NULLIF(bowl.wkts, 0), 2)
        FROM keys k JOIN players p USING (player_id) JOIN teams t ON t.team_id = k.team_id
        LEFT JOIN bat  ON bat.player_id  = k.player_id AND bat.team_id  = k.team_id
        LEFT JOIN bowl ON bowl.player_id = k.player_id AND bowl.team_id = k.team_id""", (label,))
    return conn.execute("SELECT COUNT(*) FROM season_player_stats WHERE season = ?", (label,)).fetchone()[0]


def export_season_stats(conn, folder=None):
    """Refresh the saved stats, then write them to  <folder>/psl_<season>_player_stats.csv  (one row per player
    per team) and  .json  (grouped by team).  Default folder: 'exports' next to the program / the .exe."""
    with tx(conn):
        n = save_season_stats(conn)
    out = {"players": n, "csv": None, "json": None}
    if not n:
        return out
    label = season_label(conn)
    folder = folder or os.path.join(E.APP_DIR, "exports")
    os.makedirs(folder, exist_ok=True)
    data = rows(conn.execute("""SELECT * FROM season_player_stats WHERE season = ?
                                ORDER BY team_name, runs DESC, wickets DESC, player_name""", (label,)))
    out["csv"] = os.path.join(folder, f"psl_{label}_player_stats.csv")
    with open(out["csv"], "w", newline="", encoding="utf-8-sig") as fh:      # utf-8-sig: Excel opens it correctly
        w = csv.DictWriter(fh, fieldnames=list(data[0].keys()))
        w.writeheader()
        w.writerows(data)
    by_team = {}
    for r in data:
        by_team.setdefault(r["team_name"], []).append(r)
    out["json"] = os.path.join(folder, f"psl_{label}_player_stats.json")
    with open(out["json"], "w", encoding="utf-8") as fh:
        json.dump({"season": label, "teams": by_team}, fh, indent=2, ensure_ascii=False)
    return out


def scorecard(conn, match_id):
    f = fixture(conn, match_id)
    out = {"fixture": f, "innings": []}
    if f["status"] != "played":
        return out
    second = f["away_id"] if f["bat_first_id"] == f["home_id"] else f["home_id"]
    for tid in (f["bat_first_id"], second):
        side = "home" if tid == f["home_id"] else "away"
        out["innings"].append({
            "team_id": tid, "team": f[side],
            "score": score_text(f[f"{side}_runs"], f[f"{side}_wkts"], f[f"{side}_balls"]),
            "batting": rows(conn.execute("""SELECT p.name, b.* FROM match_batting b JOIN players p USING (player_id)
                                            WHERE match_id = ? AND team_id = ? ORDER BY bat_order""", (match_id, tid))),
            "bowling": rows(conn.execute("""SELECT p.name, w.*, ROUND(w.runs * 6.0 / w.balls, 2) AS economy
                                            FROM match_bowling w JOIN players p USING (player_id)
                                            WHERE match_id = ? AND team_id <> ? ORDER BY w.rowid""", (match_id, tid))),
        })
    return out


# --------------------------------------------------------------------------
# table, leaders, player season
# --------------------------------------------------------------------------
def points_table(conn):
    return rows(conn.execute("SELECT * FROM v_points_table ORDER BY points DESC, nrr DESC, won DESC, name"))


def leaders(conn, n=10):
    bat = rows(conn.execute("""SELECT s.*, t.short_code FROM v_season_batting s JOIN teams t USING (team_id)
                               ORDER BY runs DESC, strike_rate DESC LIMIT ?""", (n,)))
    bowl = rows(conn.execute("""SELECT s.*, t.short_code FROM v_season_bowling s JOIN teams t USING (team_id)
                                ORDER BY wickets DESC, economy LIMIT ?""", (n,)))
    return bat, bowl


def player_season(conn, player_id):
    b = conn.execute("SELECT * FROM v_season_batting WHERE player_id = ?", (player_id,)).fetchone()
    w = conn.execute("SELECT * FROM v_season_bowling WHERE player_id = ?", (player_id,)).fetchone()
    inj = conn.execute("SELECT * FROM injuries WHERE player_id = ?", (player_id,)).fetchone()
    rep = conn.execute("SELECT i.*, p.name AS injured FROM injuries i JOIN players p USING (player_id) "
                       "WHERE replacement_id = ?", (player_id,)).fetchone()
    return {"batting": dict(b) if b else None, "bowling": dict(w) if w else None,
            "injury": dict(inj) if inj else None, "replaced": dict(rep) if rep else None}


# --------------------------------------------------------------------------
# injuries
# --------------------------------------------------------------------------
def report_injury(conn, account, team_id, player_id, note="", match_id=None):
    _require(account, team_id)
    tier = conn.execute("SELECT tier FROM v_player_tier WHERE player_id = ?", (player_id,)).fetchone()
    if not tier:
        raise RuleError("No such player")
    with tx(conn):
        set_actor(conn, account["username"])
        cur = conn.execute("INSERT INTO injuries (team_id, player_id, match_id, tier, note, reported_by) VALUES (?,?,?,?,?,?)",
                           (team_id, player_id, match_id, tier[0], note or "injury", account["username"]))
    return cur.lastrowid


def pending_injuries(conn, team_id=None):
    q = """SELECT i.*, p.name, t.name AS team FROM injuries i JOIN players p USING (player_id)
           JOIN teams t USING (team_id) WHERE i.replacement_id IS NULL"""
    return rows(conn.execute(q + (" AND i.team_id = ?" if team_id else "") + " ORDER BY i.injury_id",
                             (team_id,) if team_id else ()))


def all_injuries(conn):
    return rows(conn.execute("""SELECT i.*, p.name, t.name AS team, r.name AS replacement
                                FROM injuries i JOIN players p USING (player_id) JOIN teams t USING (team_id)
                                LEFT JOIN players r ON r.player_id = i.replacement_id ORDER BY i.injury_id"""))


def replacement_options(conn, injury_id, limit=60):
    """Unsigned players of the SAME tier as the injured player, strongest first."""
    inj = conn.execute("SELECT tier FROM injuries WHERE injury_id = ?", (injury_id,)).fetchone()
    if not inj:
        raise RuleError("No such injury")
    return rows(conn.execute("""SELECT ps.player_id, ps.name, ps.role, ps.tier, ROUND(ps.strength, 1) AS strength,
                                       ROUND(ps.bat_skill, 1) AS bat_skill, ROUND(ps.bowl_skill, 1) AS bowl_skill,
                                       ps.experience
                                FROM v_player_strength ps JOIN players p USING (player_id)
                                WHERE ps.tier = ? AND p.is_new_entry IN (0, 1)
                                  AND ps.player_id NOT IN (SELECT player_id FROM squad)
                                  AND ps.player_id NOT IN (SELECT player_id FROM injuries)
                                ORDER BY ps.strength DESC LIMIT ?""", (inj[0], limit)))


def sign_replacement(conn, account, injury_id, player_id):
    inj = conn.execute("SELECT team_id FROM injuries WHERE injury_id = ?", (injury_id,)).fetchone()
    if not inj:
        raise RuleError("No such injury")
    _require(account, inj[0])
    with tx(conn):
        set_actor(conn, account["username"])
        conn.execute("UPDATE injuries SET replacement_id = ?, replaced_at = datetime('now') WHERE injury_id = ?",
                     (player_id, injury_id))


# --------------------------------------------------------------------------
# a whole season in one go (bots everywhere) -- used by the tests and the "Play all" button
# --------------------------------------------------------------------------
def play_all(conn, account, rng=None, auto_teams=None, stop_before_final=False):
    rng = rng or random.Random()
    teams = set(auto_teams) if auto_teams is not None else {r[0] for r in conn.execute("SELECT team_id FROM teams")}
    results = []
    while True:
        m = next_match(conn)
        if not m or (stop_before_final and m["stage"] == "final"):
            return results
        results.append(simulate_match(conn, account, m["match_id"], rng, teams))
