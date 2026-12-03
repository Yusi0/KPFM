"""3v3 스크림(33) 기록과 보정 실력. KPFM 본 기록(matches.csv, ELO, 보정값)과는 섞지 않는다.

    python s33.py       원본(data/source/scrim3v3.csv)을 검증하고 보정 실력 순위를 출력한다

원본은 한 줄이 한 선수의 한 판이다. build.py가 이 모듈로 웹용 s33*.csv를 만든다.

보정 실력 (ridge, λ=1)
    선수-판 하나가 관측 하나: y = (킬 − 데스) × 30 / 목표 점수
    특징: 본인 +1, 상대팀 각 −1/상대 수, 같은 팀 동료 각 −0.5/동료 수
    y는 평균을 0으로 맞춰서 풀고, 결과도 평균이 0이 되게 옮긴다. 승패는 쓰지 않는다.
"""
import csv
import os
import sys
from collections import defaultdict
from dataclasses import dataclass

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SOURCE = os.path.join(HERE, "data", "source", "scrim3v3.csv")
COLUMNS = ("Game", "Date", "Session", "Map", "TargetScore", "ServerPlayers", "Nickname", "Team",
           "Kills", "Deaths", "PlayerScore", "TeamScore", "OppScore", "Result")
TEAMS = {"Phantoms": 1, "Ghosts": 2}
PROVISIONAL_BELOW = 5   # 이 판 수 미만은 잠정 (순위를 매기지 않는다)
RIDGE = 1.0
BASE_TARGET = 30        # 목표 점수가 다른 판을 맞춰 보는 기준

MATCH_HEADER = ["Round", "Date", "Map", "Target", "Nickname", "Team", "Kills", "Deaths", "Player Score",
                "Winning Team", "Team1 Score", "Team2 Score"]
BOARD_HEADER = ["Rank", "Nickname", "Rating", "Kills", "Deaths", "Wins", "Losses", "Total", "KPG", "ScorePerKill"]
TREND_HEADER = ["Nickname", "Round", "Rating"]


@dataclass
class Row:
    game: int
    date: str
    map: str
    target: int
    nickname: str
    team: int
    kills: int
    deaths: int
    score: int
    team_score: int
    opp_score: int
    won: bool
    draw: bool = False


def load(path=DEFAULT_SOURCE):
    """(rows, 오류 목록). 0킬 0데스(들어왔다가 바로 나간 선수)는 계산과 화면에서 뺀다."""
    rows, errors = [], []
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        missing = [c for c in COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            return [], [f"열이 없습니다: {', '.join(missing)}"]
        for line, r in enumerate(reader, start=2):
            r = {k: (v or "").strip() for k, v in r.items() if k}
            if not any(r.values()):
                continue
            if any("," in r[c] for c in ("Nickname", "Map")):
                errors.append(f"{line}행: 닉네임이나 맵에 쉼표가 있습니다")
                continue
            if r["Team"] not in TEAMS or r["Result"] not in ("W", "L", "D"):
                errors.append(f"{line}행: Team은 Phantoms/Ghosts, Result는 W/L/D여야 합니다")
                continue
            try:
                row = Row(int(r["Game"]), r["Date"], r["Map"].lower(), int(r["TargetScore"]), r["Nickname"],
                          TEAMS[r["Team"]], int(r["Kills"]), int(r["Deaths"]), int(r["PlayerScore"]),
                          int(r["TeamScore"]), int(r["OppScore"]), r["Result"] == "W", r["Result"] == "D")
            except ValueError:
                errors.append(f"{line}행: 숫자가 아닌 값이 있습니다")
                continue
            if not row.nickname or row.target <= 0:
                errors.append(f"{line}행: 닉네임이 비었거나 목표 점수가 0 이하입니다")
                continue
            if row.kills or row.deaths:
                rows.append(row)

    for game, part in sorted(by_game(rows).items()):
        names = [r.nickname.lower() for r in part]
        if len(names) != len(set(names)):
            errors.append(f"{game}판: 같은 닉네임이 두 번 있습니다")
        if {r.team for r in part} != {1, 2}:
            errors.append(f"{game}판: 양 팀 선수가 모두 있어야 합니다")
        elif (len({(r.team, r.won, r.draw) for r in part}) != 2
              or not (all(r.draw for r in part) or (not any(r.draw for r in part) and len({r.won for r in part}) == 2))):
            errors.append(f"{game}판: 팀별 Result가 서로 맞지 않습니다")
    return rows, errors


def by_game(rows):
    games = defaultdict(list)
    for r in rows:
        games[r.game].append(r)
    return games


def _solve(a, b):
    """가우스 소거 (부분 피벗). 릿지 항 때문에 행렬은 항상 풀린다."""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for c in range(n):
        p = max(range(c, n), key=lambda i: abs(m[i][c]))
        m[c], m[p] = m[p], m[c]
        for i in range(c + 1, n):
            factor = m[i][c] / m[c][c]
            if factor:
                for j in range(c, n + 1):
                    m[i][j] -= factor * m[c][j]
    x = [0.0] * n
    for i in range(n - 1, -1, -1):
        x[i] = (m[i][n] - sum(m[i][j] * x[j] for j in range(i + 1, n))) / m[i][i]
    return x


def ratings(rows):
    """{닉네임: 보정 실력}. 평균 0."""
    names = sorted({r.nickname for r in rows})
    if not names:
        return {}
    index = {n: i for i, n in enumerate(names)}
    observations = []
    for part in by_game(rows).values():
        for me in part:
            opponents = [o for o in part if o.team != me.team]
            mates = [o for o in part if o.team == me.team and o.nickname != me.nickname]
            x = {index[me.nickname]: 1.0}
            for o in opponents:
                x[index[o.nickname]] = -1.0 / len(opponents)
            for o in mates:
                x[index[o.nickname]] = -0.5 / len(mates)
            observations.append((x, (me.kills - me.deaths) * BASE_TARGET / me.target))
    mean = sum(y for _x, y in observations) / len(observations)
    n = len(names)
    a = [[RIDGE if i == j else 0.0 for j in range(n)] for i in range(n)]
    b = [0.0] * n
    for x, y in observations:
        for i, xi in x.items():
            b[i] += xi * (y - mean)
            for j, xj in x.items():
                a[i][j] += xi * xj
    solved = _solve(a, b)
    center = sum(solved) / n
    return {name: solved[index[name]] - center for name in names}


def board_rows(rows):
    """보정 실력 순. 잠정이 아닌 선수에게만 순위를 붙인다."""
    rating = ratings(rows)
    stats = defaultdict(lambda: {"k": 0, "d": 0, "w": 0, "t": 0, "n": 0, "kn": 0.0, "s": 0})
    for r in rows:
        s = stats[r.nickname]
        s["k"] += r.kills
        s["d"] += r.deaths
        s["w"] += r.won
        s["t"] += r.draw
        s["n"] += 1
        s["kn"] += r.kills * BASE_TARGET / r.target
        s["s"] += r.score
    out, rank = [], 0
    for name in sorted(rating, key=lambda n: (-rating[n], n)):
        s = stats[name]
        ranked = s["n"] >= PROVISIONAL_BELOW
        rank += ranked
        out.append([rank if ranked else "", name, f"{rating[name]:.2f}", s["k"], s["d"], s["w"], s["n"] - s["w"] - s["t"], s["n"],
                    f"{s['kn'] / s['n']:.1f}", round(s["s"] / s["k"]) if s["k"] else ""])
    return out


def match_rows(rows):
    out = []
    for game, part in sorted(by_game(rows).items()):
        winner = next((r.team for r in part if r.won), 0)  # 0 = 무승부
        scores = {r.team: r.team_score for r in part}
        for r in sorted(part, key=lambda r: (r.team, -r.score, r.nickname)):
            out.append([game, r.date, r.map, r.target, r.nickname, r.team, r.kills, r.deaths, r.score,
                        winner, scores[1], scores[2]])
    return out


def trend_rows(rows):
    """판이 끝날 때마다 그때까지의 기록만으로 다시 푼 보정 실력 (그 판에 뛴 선수만)."""
    out, seen = [], []
    for game, part in sorted(by_game(rows).items()):
        seen.extend(part)
        rating = ratings(seen)
        out.extend([r.nickname, game, f"{rating[r.nickname]:.2f}"] for r in sorted(part, key=lambda r: r.nickname))
    return out


def web_tables(rows):
    """{파일 이름: (헤더, 행)}"""
    return {
        "s33match.csv": (MATCH_HEADER, match_rows(rows)),
        "s33board.csv": (BOARD_HEADER, board_rows(rows)),
        "s33trend.csv": (TREND_HEADER, trend_rows(rows)),
    }


def main():
    rows, errors = load()
    for e in errors:
        print("오류 -", e)
    if errors:
        return 1
    print(f"{len(by_game(rows))}판, {len(rows)}행")
    for rank, name, rating, k, d, w, losses, n, kpg, _spk in board_rows(rows):
        print(f"{str(rank or '잠정'):>4}  {name:20s} {float(rating):+.2f}  {n}판 {w}승 {losses}패  {k}/{d}  K/G {kpg}")
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
