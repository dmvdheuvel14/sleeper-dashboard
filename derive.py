#!/usr/bin/env python3
"""Turns data/snapshot.json (written by build.py) into the files the Road to Glory site
and the iPhone widget read: data/league.json, data/matchups.json and data/espn.json.

Usage:  python3 derive.py
Run it right after build.py; the GitHub Action does both on a schedule.
"""
import json, pathlib
from decimal import Decimal, ROUND_HALF_UP

HERE = pathlib.Path(__file__).resolve().parent
DATA = HERE / "data"


def r1(x):
    # one decimal, exact halves up (19.25 -> 19.3, 11.85 stored as 11.8499.. -> 11.8), as JavaScript's toFixed(1)
    return None if x is None else float(Decimal(x).quantize(Decimal("0.1"), ROUND_HALF_UP))


def num(x):
    """Whole numbers without a trailing .0, the way the site's files have them."""
    if x is None:
        return None
    return int(x) if float(x).is_integer() else x


def stat_line(pos, st):
    st = st or {}
    g = lambda k: st.get(k) or 0
    parts = []
    if pos == "DEF":
        if g("sack"): parts.append(f"{num(g('sack'))} sacks")
        if g("int"): parts.append(f"{num(g('int'))} INT")
        if g("def_td"): parts.append(f"{num(g('def_td'))} def TD")
        if g("def_st_td"): parts.append(f"{num(g('def_st_td'))} ret TD")
        if g("safe"): parts.append(f"{num(g('safe'))} safety")
        if "pts_allow" in st: parts.append(f"{num(g('pts_allow'))} pts allowed")
        return ", ".join(parts)
    if pos == "K":
        if g("fgm"): parts.append(f"{num(g('fgm'))} FG")
        if g("xpm"): parts.append(f"{num(g('xpm'))} XP")
        return ", ".join(parts)
    for k, word in (("pass_yd", "pass yd"), ("pass_td", "pass TD"), ("pass_int", "INT"), ("rush_yd", "rush yd"),
                    ("rush_td", "rush TD"), ("rec_yd", "rec yd"), ("rec_td", "rec TD"), ("fum_lost", "fum lost")):
        if g(k): parts.append(f"{num(g(k))} {word}")
    return ", ".join(parts)


def optimal(players, pts, P, slots):
    """Best possible lineup score from the players on the roster that week."""
    cands = sorted(((pts.get(p) or 0, p) for p in players), reverse=True)
    used, total = set(), 0.0
    order = sorted([s for s in slots if s != "BN"], key=lambda s: (s in ("FLEX", "SUPER_FLEX", "REC_FLEX", "WRRB_FLEX"), s))
    flex = {"FLEX": {"RB", "WR", "TE"}, "WRRB_FLEX": {"RB", "WR"}, "REC_FLEX": {"WR", "TE"}, "SUPER_FLEX": {"QB", "RB", "WR", "TE"}}
    for s in order:
        ok = flex.get(s, {s})
        for v, p in cands:
            if p in used: continue
            fpos = set((P.get(p) or {}).get("fpos") or [(P.get(p) or {}).get("pos")])
            if fpos & ok:
                used.add(p); total += max(v, 0); break  # a negative score counts as leaving the slot empty
    return round(total, 2)


def main():
    S = json.loads((DATA / "snapshot.json").read_text())
    P = S["players"]
    name = lambda pid: (P.get(pid) or {}).get("name") or pid
    pos = lambda pid: (P.get(pid) or {}).get("pos")
    team = lambda pid: (P.get(pid) or {}).get("team") or ""
    users = {u["user_id"]: u for u in S["users"]}
    slots = S["roster_positions"]
    start_slots = [s for s in slots if s != "BN"]
    played_weeks = sorted(int(w) for w in S["matchups"])
    last = max([w for w in played_weeks if any(m["points"] for m in S["matchups"][str(w)])], default=0)

    # ---------- league.json ----------
    teams = []
    for r in sorted(S["rosters"], key=lambda r: r["roster_id"]):
        u = users.get(r["owner_id"]) or {}
        teams.append({"id": r["roster_id"], "name": u.get("team_name") or u.get("display_name") or f"Team {r['roster_id']}",
                      "user": u.get("display_name") or ""})

    weeks = {}
    for w in range(1, last + 1):
        ms = S["matchups"][str(w)]
        by_mid = {}
        for m in ms: by_mid.setdefault(m["matchup_id"], []).append(m["roster_id"])
        rows = []
        for m in sorted(ms, key=lambda m: m["roster_id"]):
            pp = m["players_points"]
            st = [p for p in m["starters"] if p and p != "0"]
            opp = next((x for x in by_mid.get(m["matchup_id"], []) if x != m["roster_id"]), None)
            sp = [(pp.get(p) or 0, p) for p in st]
            best = max(sp, key=lambda x: x[0]) if sp else (0, None)
            worst = (0, None)
            for v, p in sp:  # lowest score; on a tie the later starter
                if worst[1] is None or v <= worst[0]: worst = (v, p)
            bypos = {}
            for v, p in sp: bypos[pos(p)] = bypos.get(pos(p), 0) + v
            rows.append({"id": m["roster_id"], "pts": m["points"], "opp": opp,
                         "opt": optimal(m["players"], pp, P, slots),
                         "best": [name(best[1]), num(best[0])], "worst": [name(worst[1]), num(worst[0])], "pos": bypos})
        weeks[str(w)] = rows

    future = {}
    fut = dict(S.get("future") or {})
    for w in sorted(int(x) for x in fut):
        if w <= last: continue
        pairs = {}
        for m in fut[str(w)]:
            if m["matchup_id"] is not None: pairs.setdefault(m["matchup_id"], []).append(m["roster_id"])
        future[str(w)] = sorted(sorted(v) for v in pairs.values() if len(v) == 2)

    SR = S.get("season_rank") or {}
    draft, dpos_of = [], {}
    if S.get("draft"):
        seen = {}
        for p in sorted(S["draft"]["picks"], key=lambda p: p["pick_no"]):
            pid = p["player_id"]; ps = pos(pid)
            seen[ps] = seen.get(ps, 0) + 1
            dpos_of[pid] = (p["round"], p["pick_no"], seen[ps], p["roster_id"])
            rk = SR.get(pid) or [None, None]
            draft.append([p["round"], p["slot"], p["roster_id"], name(pid), ps, num(rk[0]), None if rk[1] is None else num(round(rk[1], 2)), seen[ps]])

    # stats per week, for games played, misses, byes and form
    stats = {int(w): v for w, v in (S.get("stats") or {}).items()}
    def acquired(pid, rid):
        best = None
        for w, ts in (S.get("transactions") or {}).items():
            for t in ts:
                if (t.get("adds") or {}).get(pid) == rid and (best is None or (t.get("created") or 0) > (best.get("created") or 0)):
                    best = t
        if best:
            k = {"waiver": "Waiver", "free_agent": "Free agent", "trade": "Trade"}.get(best["type"], best["type"].title())
            return {"k": k, "week": best.get("leg"), "faab": (best.get("bid") or 0) if best["type"] == "waiver" else 0}
        if pid in dpos_of:
            rd, pk, dp, _ = dpos_of[pid]
            return {"k": "Draft", "round": rd, "pick": pk, "dpos": dp}
        return {"k": "Free agent", "week": None, "faab": 0}

    rosters, pinfo = [], {}
    for r in sorted(S["rosters"], key=lambda r: r["roster_id"]):
        rows = []
        for pid in sorted(r["players"]):
            rk = SR.get(pid) or [None, None]
            flag = 2 if pid in (r.get("reserve") or []) else 1 if pid in r["starters"] else 0
            rows.append([name(pid), pos(pid), team(pid), num(rk[0]), None if rk[1] is None else num(round(rk[1], 2)), flag, pid])
            gp, tot, games, missed, bye = 0, 0.0, [], 0, 0
            tm = team(pid)
            for w in range(1, last + 1):
                sw = stats.get(w) or {}
                x = (sw.get("p") or {}).get(pid)
                if x and x.get("gp"):
                    gp += 1; v = x.get("pts_ppr") or 0; tot += v; games.append(num(round(v, 1)))
                elif tm and tm in (sw.get("played") or []):
                    missed += 1
                elif tm:
                    bye = 1
            l4 = games[-4:]
            pinfo[pid] = {"gp": gp, "ppg": num(round(tot / gp, 1)) if gp else 0, "l4": l4,
                          "l4avg": num(round(sum(l4) / len(l4), 1)) if l4 else 0, "missed": missed, "bye": bye,
                          "how": acquired(pid, r["roster_id"])}
        rosters.append({"id": r["roster_id"], "starters": r["starters"], "players": rows})

    league = {"fetched": S.get("fetched_at"), "league": S["league"], "teams": teams, "weeks": weeks, "future": future,
              "draft": draft, "rosters": rosters, "pinfo": pinfo}

    # ---------- matchups.json ----------
    proj = S.get("proj") or {}
    # Freeze each player's projection at kickoff: once he has stats for the week being played,
    # keep the projection from the previous run (the last one before his game) instead of Sleeper's newer number.
    old_m_path = DATA / "matchups.json"
    old_next = (json.loads(old_m_path.read_text()).get("next") if old_m_path.exists() else None) or {}
    frozen = {}
    for g in old_next.get("games") or []:
        for sd in g:
            for row in sd["st"]:
                frozen[(old_next.get("w"), sd["id"], row[1])] = row[4]
    sx = S.get("statx") or {}
    def kicked_off(pid, w):
        x = (sx.get("p") or {}).get(pid) if sx.get("w") == w else None
        return bool(x and (x.get("gp") or x.get("pts_ppr")))
    def side(m, w, done):
        pw = proj.get(str(w)) or {}
        st_rows = []
        for slot, pid in zip(start_slots, m["starters"]):
            if not pid or pid == "0":
                st_rows.append([slot, "Empty", "", "", 0, 0 if done else None, ""]); continue
            x = ((stats.get(w) or {}).get("p") or {}).get(pid)
            pr = num(r1(pw.get(pid) or 0))
            if not done and kicked_off(pid, w) and (w, m["roster_id"], name(pid)) in frozen:
                pr = frozen[(w, m["roster_id"], name(pid))]
            st_rows.append([slot, name(pid), pos(pid), team(pid), pr,
                            num(r1(m["players_points"].get(pid) or 0)) if done else None, stat_line(pos(pid), x) if done else ""])
        bench = []
        if done:
            b = [p for p in m["players"] if p not in m["starters"]]
            b.sort(key=lambda p: -(m["players_points"].get(p) or 0))
            bench = [[name(p), pos(p), num(r1(m["players_points"].get(p) or 0))] for p in b[:3]]
        return {"id": m["roster_id"], "pts": num(m["points"]) if done else None,
                "proj": num(r1(sum(row[4] or 0 for row in st_rows))), "st": st_rows, "bench": bench}

    def games(ms, w, done):
        by = {}
        for m in ms:
            if m["matchup_id"] is not None: by.setdefault(m["matchup_id"], []).append(m)
        return [[side(m, w, done) for m in sorted(v, key=lambda m: m["roster_id"])] for k, v in sorted(by.items()) if len(v) == 2]

    mweeks = {str(w): games(S["matchups"][str(w)], w, True) for w in range(1, last + 1)}
    nxt = None
    fw = sorted(int(x) for x in fut if int(x) > last)
    if fw:
        nxt = {"w": fw[0], "games": games(fut[str(fw[0])], fw[0], False)}
    matchups = {"weeks": mweeks, "next": nxt}

    # ---------- espn.json: ESPN ids for player photos (keeps ids already known) ----------
    espn_path = DATA / "espn.json"
    espn = json.loads(espn_path.read_text()) if espn_path.exists() else {}
    for pid, p in P.items():
        if p.get("espn") and p.get("name"): espn[p["name"]] = str(p["espn"])

    # keep the old timestamp when nothing else changed, so an unchanged week makes no new commit
    old_path = DATA / "league.json"
    if old_path.exists():
        try:
            old = json.loads(old_path.read_text())
            if {**old, "fetched": None} == {**league, "fetched": None}: league["fetched"] = old.get("fetched")
        except ValueError:
            pass
    (DATA / "league.json").write_text(json.dumps(league, separators=(",", ":")))
    (DATA / "matchups.json").write_text(json.dumps(matchups, separators=(",", ":")))
    espn_path.write_text(json.dumps(espn, separators=(",", ":")))
    print(f"derive: weeks 1-{last}, next week {nxt and nxt['w']}, {len(pinfo)} players")


if __name__ == "__main__":
    main()
