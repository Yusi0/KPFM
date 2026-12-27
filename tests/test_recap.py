"""시즌 결산(recap.json) 계산. 실행: python tests/test_recap.py"""
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import engine  # noqa: E402
import recap  # noqa: E402
import s33  # noqa: E402


def _rows(rnd, winner=1):
    return [engine.Row(rnd, nick, team, kills, deaths, "metro", winner, "tdm", 100, 90)
            for nick, team, kills, deaths in (("a", 1, 30, 10), ("b", 1, 20, 20), ("c", 2, 15, 25), ("d", 2, 10, 30))]


def test_only_season_2():
    out = recap.build(_rows(92) + _rows(93) + _rows(94, winner=2), [(93, "2026-10-05")])
    assert out["totals"] == {"rounds": 2, "players": 4, "kills": 150, "ranked": 0}
    assert out["dates"] == {"from": "2026-10-05", "to": "2026-10-05"}
    a = out["players"]["a"]
    assert (a["games"], a["wins"], a["losses"], a["kdr"], a["winStreak"]) == (2, 1, 1, 3.0, 1)
    assert a["mate"] == {"nickname": "b", "games": 2, "wins": 1}
    assert a["maps"][0]["map"] == "Metro"


def test_scrim_kept_apart():
    scrim = [s33.Row(game, date, "desert1", 30, nick, team, kills, 10, 100, 30, 20, team == 1)
             for game, date in ((1, "2026-09-01"), (2, "2026-11-15"))
             for nick, team, kills in (("a", 1, 30), ("x", 2, 5))]
    out = recap.build(_rows(93), [(93, "2026-10-05")], scrim=scrim)
    assert out["s33"]["totals"] == {"games": 1, "players": 2, "kills": 35}
    a = out["s33"]["players"]["a"]
    assert (a["games"], a["wins"], a["kdr"], a["rank"]) == (1, 1, 3.0, None)
    assert a["bestGame"]["kills"] == 30 and out["s33"]["mostKills"]["nickname"] == "a"
    assert out["players"]["a"]["kills"] == 30 and "x" not in out["players"]


def test_no_season_2_rows():
    assert recap.build(_rows(1)) is None


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
        except Exception:
            failed += 1
            print(f"실패: {name}")
            traceback.print_exc()
    print(f"\n{len(tests) - failed}/{len(tests)} 통과")
    sys.exit(1 if failed else 0)
