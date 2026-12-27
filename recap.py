"""시즌 결산(recap.json)을 만든다. 리캡 페이지(recap.html)와 디스코드 봇이 같은 파일을 읽는다.

build.py가 호출한다. 시즌 2 경기만 쓰며, 계산에서 뺀 기록(excluded.csv)은 들어오지 않는다.
players의 키는 소문자 닉네임이다. 3v3(33) 기록은 본 기록과 더하지 않고 s33 아래에 따로 둔다.
"""
import itertools
import os
import re
from collections import Counter, defaultdict

import engine
import insight
import s33

SEASON = 2
RANKED_MIN = 6          # 배치(5판 이하)를 벗어난 선수만 순위를 매긴다
GAME_KDR_MIN_KILLS = 20  # 한 판 KDR 기록의 최소 킬
MAP_MIN = 3             # 개인의 '잘한 맵'으로 꼽는 최소 판 수
PAIR_MIN = 5            # 최고 승률 조합의 최소 판 수

HERE = os.path.dirname(os.path.abspath(__file__))


def map_names(path=os.path.join(HERE, "maps.js")):
    """표시 이름은 maps.js 한 곳에서만 관리한다."""
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8-sig") as f:
        return dict(re.findall(r'^\s*(\w+):\s*"([^"]*)"', f.read(), re.M))


def _ratio(a, b):
    return round(a / b, 2) if b else float(a)


def _pct(a, b):
    return round(100 * a / b, 1) if b else 0.0


def _result(row):
    if row.winning_team == 0:
        return "d"
    return "w" if row.team == row.winning_team else "l"


def scrim_summary(rows):
    """3v3 요약. 순위(보정 실력)는 s33의 기준대로 잠정이 아닌 선수에게만 있다. 기록이 없으면 None."""
    if not rows:
        return None
    games = s33.by_game(rows)
    board = s33.board_rows(rows)
    ranked = [b for b in board if b[0] != ""]
    mates = defaultdict(lambda: defaultdict(Counter))
    for part in games.values():
        for a, b in itertools.permutations(part, 2):
            if a.team == b.team:
                mates[a.nickname][b.nickname].update(["g", "w" if a.won else "l"])
    names = map_names()

    def game(r):
        return {"nickname": r.nickname, "date": r.date, "map": names.get(r.map, r.map), "kills": r.kills, "deaths": r.deaths}

    def top(pool):
        return game(max(pool, key=lambda r: (r.kills, -r.deaths, -r.game)))

    def best_game(nick):
        return top([r for r in rows if r.nickname == nick])

    players = {}
    for rank, nick, rating, kills, deaths, wins, losses, total, *_rest in board:
        mate = None
        if mates[nick]:
            other, c = min(mates[nick].items(), key=lambda kv: (-kv[1]["g"], -kv[1]["w"], kv[0].lower()))
            mate = {"nickname": other, "games": c["g"], "wins": c["w"]}
        players[nick.lower()] = {
            "nickname": nick, "games": total, "wins": wins, "losses": losses, "draws": total - wins - losses,
            "kills": kills, "deaths": deaths, "kdr": _ratio(kills, deaths), "winrate": _pct(wins, total),
            "rating": float(rating), "rank": rank or None, "mate": mate, "kpg": round(kills / total, 1),
            "bestGame": best_game(nick),
        }
    most = sorted(players.values(), key=lambda p: (-p["games"], p["nickname"].lower()))
    return {
        "totals": {"games": len(games), "players": len(players), "kills": sum(r.kills for r in rows)},
        "most": [{"nickname": p["nickname"], "value": p["games"]} for p in most[:5]],
        "best": [{"nickname": b[1], "value": float(b[2])} for b in ranked[:5]],
        "mostKills": top(rows),
        "dates": {"from": min(r.date for r in rows), "to": max(r.date for r in rows)},
        "players": players,
    }


def build(rows, dates=(), season=SEASON, scrim=()):
    """dates는 [(라운드, YYYY-MM-DD)]. 그 시즌 기록이 없으면 None."""
    part = dict(insight.season_parts(rows)).get(season)
    if not part:
        return None
    names = map_names()
    day = dict(dates)
    by_round, by_player = defaultdict(list), defaultdict(list)
    for r in sorted(part, key=lambda r: (r.round, r.team, r.nickname.lower())):
        by_round[r.round].append(r)
        by_player[r.nickname].append(r)

    def map_label(key):
        return names.get((key or "").lower(), key)

    def game(r):
        return {"nickname": r.nickname, "round": r.round, "date": day.get(r.round), "map": map_label(r.map),
                "kills": r.kills, "deaths": r.deaths, "kdr": _ratio(r.kills, r.deaths)}

    mates, rivals = defaultdict(lambda: defaultdict(Counter)), defaultdict(lambda: defaultdict(Counter))
    pairs = defaultdict(Counter)
    for group in by_round.values():
        for a, b in itertools.permutations(group, 2):
            book = mates if a.team == b.team else rivals
            book[a.nickname][b.nickname].update(["g", _result(a)])
            if a.team == b.team and a.nickname.lower() < b.nickname.lower():
                pairs[(a.nickname, b.nickname)].update(["g", _result(a)])

    insights = insight.compute_insights(part, engine.compute(part))
    players = {}
    for nick, games in by_player.items():
        res = Counter(_result(r) for r in games)
        kills, deaths = sum(r.kills for r in games), sum(r.deaths for r in games)
        streak = best_streak = 0
        for r in games:
            streak = streak + 1 if _result(r) == "w" else 0
            best_streak = max(best_streak, streak)
        per_map = defaultdict(list)
        for r in games:
            if r.map and r.map.lower() != "na":
                per_map[r.map].append(r)
        maps = [{"map": map_label(m), "games": len(g), "kdr": _ratio(sum(r.kills for r in g), sum(r.deaths for r in g)),
                 "winrate": _pct(sum(_result(r) == "w" for r in g), len(g))} for m, g in per_map.items()]
        maps.sort(key=lambda m: (-m["games"], m["map"]))
        eligible = [m for m in maps if m["games"] >= MAP_MIN]

        def most(book):
            if not book[nick]:
                return None
            other, c = min(book[nick].items(), key=lambda kv: (-kv[1]["g"], -kv[1]["w"], kv[0].lower()))
            return {"nickname": other, "games": c["g"], "wins": c["w"]}

        players[nick.lower()] = {
            "nickname": nick, "games": len(games), "wins": res["w"], "losses": res["l"], "draws": res["d"],
            "kills": kills, "deaths": deaths, "kdr": _ratio(kills, deaths), "winrate": _pct(res["w"], len(games)),
            "kpg": round(kills / len(games), 1), "adj": round(insights[nick]["adj"], 2),
            "ranked": len(games) >= RANKED_MIN, "ranks": {}, "winStreak": best_streak,
            "bestGame": game(max(games, key=lambda r: (r.kills, _ratio(r.kills, r.deaths), -r.round))),
            "bestMap": max(eligible, key=lambda m: (m["kdr"], m["games"])) if eligible else None,
            "maps": maps, "mate": most(mates), "rival": most(rivals),
            "series": [{"round": r.round, "kills": r.kills, "deaths": r.deaths, "result": _result(r)} for r in games],
        }

    ranked = [p for p in players.values() if p["ranked"]]
    leaders = {}
    for key in ("kdr", "adj", "winrate", "kpg", "games"):
        pool = list(players.values()) if key == "games" else ranked
        order = sorted(pool, key=lambda p: (-p[key], -p["games"], p["nickname"].lower()))
        for p in order:
            p["ranks"][key] = {"rank": 1 + sum(q[key] > p[key] for q in pool), "of": len(pool)}
        leaders[key] = [{"nickname": p["nickname"], "value": p[key], "games": p["games"]} for p in order[:5]]

    all_rows = [r for group in by_round.values() for r in group]
    scored = [(abs(g[0].team1_score - g[0].team2_score), -rnd, g[0]) for rnd, g in by_round.items()
              if g[0].team1_score is not None and g[0].team2_score is not None]
    records = {
        "mostKills": game(max(all_rows, key=lambda r: (r.kills, _ratio(r.kills, r.deaths), -r.round))),
        "bestGameKdr": None, "closestRound": None, "longestWinStreak": None, "topPair": None, "bestPair": None,
    }
    big = [r for r in all_rows if r.kills >= GAME_KDR_MIN_KILLS]
    if big:
        records["bestGameKdr"] = game(max(big, key=lambda r: (_ratio(r.kills, r.deaths), r.kills, -r.round)))
    if scored:
        _gap, _neg, r = min(scored, key=lambda x: x[:2])
        records["closestRound"] = {"round": r.round, "date": day.get(r.round), "map": map_label(r.map),
                                   "phantom": r.team1_score, "ghost": r.team2_score}
    streaker = max(players.values(), key=lambda p: (p["winStreak"], -p["games"]))
    records["longestWinStreak"] = {"nickname": streaker["nickname"], "wins": streaker["winStreak"]}

    def pair(item):
        (a, b), c = item
        return {"nicknames": [a, b], "games": c["g"], "wins": c["w"], "winrate": _pct(c["w"], c["g"])}

    if pairs:
        records["topPair"] = pair(min(pairs.items(), key=lambda kv: (-kv[1]["g"], -kv[1]["w"], kv[0])))
        steady = [kv for kv in pairs.items() if kv[1]["g"] >= PAIR_MIN]
        if steady:
            records["bestPair"] = pair(min(steady, key=lambda kv: (-kv[1]["w"] / kv[1]["g"], -kv[1]["g"], kv[0])))

    map_count = Counter(g[0].map for g in by_round.values() if g[0].map and g[0].map.lower() != "na")
    have_dates = sorted(day[r] for r in by_round if r in day)
    return {
        "season": season,
        "rounds": {"first": min(by_round), "last": max(by_round)},
        "dates": {"from": have_dates[0], "to": have_dates[-1]} if have_dates else None,
        "totals": {"rounds": len(by_round), "players": len(players), "kills": sum(r.kills for r in all_rows),
                   "ranked": len(ranked)},
        "maps": [{"map": map_label(m), "rounds": n} for m, n in sorted(map_count.items(), key=lambda kv: (-kv[1], kv[0]))],
        "records": records,
        "leaders": leaders,
        "players": players,
        # 시즌 첫 경기 날짜 이후의 3v3만 센다
        "s33": scrim_summary([r for r in scrim if not have_dates or r.date >= have_dates[0]]),
    }
