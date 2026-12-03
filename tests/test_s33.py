"""3v3 스크림(33) 계산과 검증. 실행: python tests/test_s33.py"""
import os
import sys
import tempfile
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import s33  # noqa: E402


def _row(game, nick, team, k, d, won, target=30):
    return s33.Row(game, "2026-12-01", "metro", target, nick, team, k, d, k * 100, 30, 20, won)


def _game(game=1):
    return [_row(game, "a", 1, 14, 6, True), _row(game, "b", 1, 10, 10, True),
            _row(game, "c", 2, 10, 10, False), _row(game, "d", 2, 6, 14, False)]


def _load(lines):
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "s.csv")
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            f.write("\n".join([",".join(s33.COLUMNS), *lines]) + "\n")
        return s33.load(path)


def _line(nick, team, result, k=10, d=10):
    return f"1,2026-12-01,dawn,Metro,30,6,{nick},{team},{k},{d},1000,30,20,{result}"


def test_ratings_follow_kill_death_margin():
    r = s33.ratings(_game())
    assert abs(sum(r.values())) < 1e-9
    assert r["a"] > r["b"] > r["d"]


def test_margin_is_scaled_by_target_score():
    short = s33.ratings(_game())
    long = s33.ratings([_row(1, "a", 1, 28, 12, True, 60), _row(1, "b", 1, 20, 20, True, 60),
                        _row(1, "c", 2, 20, 20, False, 60), _row(1, "d", 2, 12, 28, False, 60)])
    assert all(abs(short[n] - long[n]) < 1e-9 for n in short)


def test_few_games_are_provisional_without_rank():
    rows = [r for g in range(1, 6) for r in _game(g)] + [_row(6, "e", 1, 9, 3, True), _row(6, "a", 2, 3, 9, False)]
    board = {line[1]: line for line in s33.board_rows(rows)}
    assert board["e"][0] == ""
    assert sorted(board[n][0] for n in "abcd") == [1, 2, 3, 4]


def test_zero_zero_player_is_ignored():
    rows, errors = _load([_line("a", "Phantoms", "W"), _line("b", "Ghosts", "L"), _line("gone", "Ghosts", "L", 0, 0)])
    assert not errors
    assert [r.nickname for r in rows] == ["a", "b"]


def test_bad_records_are_errors():
    assert _load([_line("a", "Phantoms", "W"), _line("b", "Ghosts", "W")])[1]       # 두 팀 모두 승리
    assert _load([_line("a", "Phantoms", "W"), _line("a", "Ghosts", "L")])[1]       # 같은 닉네임
    assert _load([_line("a", "Phantoms", "W"), _line("b", "Red", "L")])[1]          # 없는 팀


def test_draw_counts_as_game_but_not_win_or_loss():
    rows, errors = _load([_line("a", "Phantoms", "D"), _line("b", "Ghosts", "D")])
    assert not errors
    assert all(line[5:8] == [0, 0, 1] for line in s33.board_rows(rows))      # 승, 패, 판
    assert {line[9] for line in s33.match_rows(rows)} == {0}                 # Winning Team
    assert _load([_line("a", "Phantoms", "D"), _line("b", "Ghosts", "L")])[1]


def test_repository_source_is_valid():
    rows, errors = s33.load()
    assert rows and not errors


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
