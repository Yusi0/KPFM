"""원본(data/source/matches.csv)에서 웹용 CSV를 만든다.

    python build.py                 검증 후 out/ 폴더에 lboard.csv, match.csv, aftercalc.csv 생성 (웹에는 영향 없음)
    python build.py --check         검증만 한다 (파일을 만들지 않음)
    python build.py --publish       웹이 읽는 이 폴더의 lboard.csv, match.csv, aftercalc.csv를 갱신
    python build.py --push          --publish 후 변경 내용을 확인받고 git add/commit/push까지 한다
"""
import argparse
import csv
import io
import json
import os
import subprocess
import sys
import time

import engine
import insight
import recap
import s33

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SOURCE = os.path.join(HERE, "data", "source", "matches.csv")
DEFAULT_OUT = os.path.join(HERE, "out")
DATES_SOURCE = os.path.join(HERE, "data", "source", "rounds.csv")
# 경기 상세 창에만 보여 주고 스탯·ELO 계산에서는 뺀 기록 (버그 등). matches.csv와 같은 형식이며 같은 행을 두 파일에 넣지 않는다
EXCLUDED_SOURCE = os.path.join(HERE, "data", "source", "excluded.csv")
# season*.csv는 웹이 읽는 시즌별 값 (시즌마다 1500에서 새로 계산). lboard/aftercalc/insight.csv는 전 라운드 합산 값으로 디스코드 봇 호환용
WEB_FILES = ("lboard.csv", "match.csv", "aftercalc.csv", "insight.csv",
             "seasonboard.csv", "seasoncalc.csv", "seasoninsight.csv", "seasontrend.csv", "rounds.csv",
             "s33match.csv", "s33board.csv", "s33trend.csv", "excluded.csv",
             "recap.json")


def _cell(v):
    return "" if v is None else v


def _csv_text(header, rows):
    buf = io.StringIO(newline="")
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows(rows)
    return buf.getvalue()


class FileLockedError(OSError):
    """다른 프로그램(엑셀, OneDrive 동기화 등)이 파일을 잡고 있어 쓸 수 없을 때."""


def _is_writable(path):
    """이미 있는 파일을 쓸 수 있는지 (다른 프로그램이 잠그고 있으면 False). 내용은 바꾸지 않는다."""
    try:
        open(path, "ab").close()
        return True
    except PermissionError:
        return False


def _write_text(path, text):
    # CSV는 엑셀용 BOM을 붙이고, JSON은 붙이지 않는다 (JSON.parse가 BOM에서 실패한다)
    with open(path, "w", newline="", encoding="utf-8" if path.endswith(".json") else "utf-8-sig") as f:
        f.write(text)


def write_all_or_nothing(items, retries=8, wait=0.5):
    """{경로: 내용}을 전부 쓰거나, 하나라도 못 쓰면 아무것도 바꾸지 않는다.

    OneDrive 동기화나 엑셀이 잠깐 잡고 있는 경우가 있어 몇 번 기다려 본다. 그래도 안 되면 FileLockedError.
    쓰는 도중 실패하면 이미 쓴 파일은 원래 내용으로 되돌린다 (파일들이 서로 맞지 않는 상태를 남기지 않기 위해)."""
    locked = []
    for _ in range(retries):
        locked = [p for p in items if os.path.exists(p) and not _is_writable(p)]
        if not locked:
            break
        time.sleep(wait)
    if locked:
        raise FileLockedError("다른 프로그램이 사용 중이라 쓸 수 없습니다: " + ", ".join(os.path.basename(p) for p in locked))
    originals = {p: (open(p, "rb").read() if os.path.exists(p) else None) for p in items}
    try:
        for path, text in items.items():
            _write_text(path, text)
    except Exception:
        for path, data in originals.items():
            try:
                if data is None:
                    if os.path.exists(path):
                        os.remove(path)
                else:
                    with open(path, "wb") as f:
                        f.write(data)
            except OSError:
                pass
        raise


def leaderboard_rows(result):
    ordered = sorted(result.players.values(), key=lambda p: (-p.elo, -p.total, p.nickname))
    return [(i, p.nickname, p.kills, p.deaths, p.wins, p.losses, p.total, p.elo, p.tier)
            for i, p in enumerate(ordered, start=1)]


def match_rows(rows):
    ordered = sorted(rows, key=lambda r: (r.round, r.team, r.nickname))
    return [(r.round, r.nickname, r.team, r.kills, r.deaths, r.winning_team, _cell(r.map), _cell(r.mode),
             _cell(r.team1_score), _cell(r.team2_score), _cell(r.player_score)) for r in ordered]


def aftercalc_rows(result):
    return sorted(((rnd, nick, elo) for rnd, nick, _k, _d, _kdr, elo in result.history), key=lambda x: (x[0], x[1]))


def season_board_rows(rows):
    return [(sid, *line) for sid, part in insight.season_parts(rows) for line in leaderboard_rows(engine.compute(part))]


def season_calc_rows(rows):
    return [(sid, *line) for sid, part in insight.season_parts(rows) for line in aftercalc_rows(engine.compute(part))]


def read_round_dates(path=DATES_SOURCE):
    """data/source/rounds.csv에서 [(라운드, YYYY-MM-DD)]를 읽는다. 파일이 없으면 빈 목록 (날짜는 없어도 된다)."""
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8-sig") as f:
        return sorted((int(r["Round"]), r["Date"].strip()) for r in csv.DictReader(f) if r.get("Round") and r.get("Date"))


def date_rows(rows, dates):
    """실제로 있는 라운드의 날짜만 (라운드 순)."""
    have = {r.round for r in rows}
    return [(rnd, d) for rnd, d in dates if rnd in have]


def read_excluded(path=EXCLUDED_SOURCE):
    """제외 기록을 (rows, issues)로 읽는다. 파일이 없으면 빈 목록."""
    return engine.load_matches(path) if os.path.exists(path) else ([], [])


def s33_files(directory, scrim_rows):
    """3v3 스크림(33)의 웹용 CSV. 본 기록과 섞이지 않는 별도 파일이다."""
    return {os.path.join(directory, name): _csv_text(header, table)
            for name, (header, table) in s33.web_tables(scrim_rows).items()}


def write_web_csvs(directory, rows, result, dates=None, scrim_rows=None, excluded=None):
    os.makedirs(directory, exist_ok=True)
    if scrim_rows is None:
        scrim_rows = s33.load()[0] if os.path.exists(s33.DEFAULT_SOURCE) else []
    if excluded is None:
        excluded = read_excluded()[0]
    round_dates = read_round_dates() if dates is None else dates
    write_all_or_nothing({
        os.path.join(directory, "recap.json"): json.dumps(recap.build(rows, round_dates, scrim=scrim_rows), ensure_ascii=False,
                                                          separators=(",", ":")),
        os.path.join(directory, "excluded.csv"): _csv_text(
            ["Round", "Nickname", "Team", "Kills", "Deaths", "Player Score"],
            [(r.round, r.nickname, r.team, r.kills, r.deaths, _cell(r.player_score)) for r in excluded]),
        **s33_files(directory, scrim_rows),
        os.path.join(directory, "lboard.csv"): _csv_text(
            ["Rank", "Nickname", "Kills", "Deaths", "Wins", "Losses", "Total", "ELO", "Tier"], leaderboard_rows(result)),
        os.path.join(directory, "match.csv"): _csv_text(
            ["Round", "Nickname", "Team", "Kills", "Deaths", "Winning Team", "Map", "Mode",
             "Team1 Score", "Team2 Score", "Player Score"], match_rows(rows)),
        os.path.join(directory, "aftercalc.csv"): _csv_text(["Round", "Nickname", "ELO"], aftercalc_rows(result)),
        os.path.join(directory, "insight.csv"): _csv_text(
            ["Nickname", "Games", "Adj", "AdjRank", "OppAvg", "Text"],
            insight.insight_rows(result, insight.compute_insights(rows, result))),
        os.path.join(directory, "seasonboard.csv"): _csv_text(
            ["Season", "Rank", "Nickname", "Kills", "Deaths", "Wins", "Losses", "Total", "ELO", "Tier"], season_board_rows(rows)),
        os.path.join(directory, "seasoncalc.csv"): _csv_text(["Season", "Round", "Nickname", "ELO"], season_calc_rows(rows)),
        os.path.join(directory, "seasoninsight.csv"): _csv_text(
            ["Season", "Nickname", "Games", "Adj", "Text"], insight.season_insight_rows(rows)),
        os.path.join(directory, "seasontrend.csv"): _csv_text(
            ["Season", "Nickname", "Round", "Adj"], insight.season_trend_rows(rows)),
        os.path.join(directory, "rounds.csv"): _csv_text(
            ["Round", "Date"], date_rows(rows, round_dates)),
    })


def read_previous_elos(path, season):
    """이전 seasonboard.csv에서 그 시즌의 {닉네임: (ELO, 경기 수)}를 읽는다. 없으면 빈 dict."""
    if not os.path.exists(path):
        return {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        return {r["Nickname"]: (int(r["ELO"]), int(r["Total"])) for r in csv.DictReader(f) if r["Season"] == str(season)}


def print_diff(previous, result, label):
    if not previous:
        print(f"(비교할 {label}이 없습니다)")
        return
    now = {n: (p.elo, p.total) for n, p in result.players.items()}
    added = sorted(set(now) - set(previous))
    removed = sorted(set(previous) - set(now))
    changed = sorted(((n, previous[n][0], now[n][0]) for n in now if n in previous and previous[n][0] != now[n][0]),
                     key=lambda x: -abs(x[2] - x[1]))
    print(f"\n[{label} 대비] ELO 변경 {len(changed)}명, 새 선수 {len(added)}명, 사라진 선수 {len(removed)}명")
    for n, a, b in changed[:30]:
        print(f"  {n:24s} {a:5d} -> {b:5d} ({b - a:+d})")
    if len(changed) > 30:
        print(f"  ... 외 {len(changed) - 30}명")
    if added: print("  새 선수:", ", ".join(added[:20]))
    if removed: print("  사라진 선수:", ", ".join(removed[:20]))


GIT_PATHS = ["data/source/matches.csv", "data/source/rounds.csv", "data/source/scrim3v3.csv", "data/source/excluded.csv", *WEB_FILES]


def _git(*args):
    return subprocess.run(["git", *args], cwd=HERE, capture_output=True, text=True, encoding="utf-8", errors="replace")


def git_publish(message, assume_yes):
    """원본 + 웹용 CSV 3개만 커밋하고 푸시한다. 다른 파일은 건드리지 않는다. 반환: 종료 코드."""
    try:
        status = _git("status", "--porcelain", "--", *GIT_PATHS)
    except FileNotFoundError:
        print("⚠ 'git' 명령어를 찾을 수 없습니다. Git이 설치되어 있는지 확인해주세요.")
        return 1
    if status.returncode != 0:
        print(f"⚠ git 상태를 확인하지 못했습니다: {status.stderr.strip()}")
        return 1
    changed = [line for line in status.stdout.splitlines() if line.strip()]
    if not changed:
        print("\nℹ️ 원본과 웹용 CSV에 변경이 없어 커밋할 내용이 없습니다. 푸시하지 않았습니다.")
        return 0
    print("\n변경된 파일:")
    for line in changed:
        print("  ", line)
    if not assume_yes and input(f"\n>> 커밋 메시지 '{message}'로 커밋하고 푸시할까요? [y/n]: ").strip().lower() != "y":
        print("⛔ 푸시하지 않았습니다. (CSV는 이미 갱신되어 있습니다)")
        return 0

    for step in (["add", "--", *GIT_PATHS], ["commit", "-m", message, "--", *GIT_PATHS]):
        r = _git(*step)
        if r.returncode != 0:
            print(f"⚠ git {step[0]} 실패:\n{(r.stdout + r.stderr).strip()}")
            return 1
    print("✅ 커밋 완료")
    r = _git("push")
    if r.returncode != 0:
        print(f"⚠ 푸시 실패 (커밋은 로컬에 남아 있습니다):\n{r.stderr.strip()}")
        return 1
    print("✅ 푸시 성공! 라이브 사이트에 수 분 내에 반영됩니다.")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="원본 matches.csv에서 웹용 CSV를 만든다")
    ap.add_argument("--source", default=DEFAULT_SOURCE, help="원본 CSV (기본: data/source/matches.csv)")
    ap.add_argument("--out", default=DEFAULT_OUT, help="결과 폴더 (기본: out/)")
    ap.add_argument("--check", action="store_true", help="검증만 하고 파일은 만들지 않음")
    ap.add_argument("--publish", action="store_true", help="웹이 읽는 이 폴더의 CSV 3개를 갱신")
    ap.add_argument("--push", action="store_true", help="--publish 후 git add/commit/push (확인 후 진행)")
    ap.add_argument("--yes", action="store_true", help="--push 확인 질문 없이 진행")
    ap.add_argument("-m", "--message", help="--push 커밋 메시지 (기본: 자동 생성)")
    ap.add_argument("--strict", action="store_true", help="경고도 오류로 취급")
    args = ap.parse_args(argv)
    if args.push:
        args.publish = True

    rows, issues = engine.load_matches(args.source)
    if not any(i.level == "error" for i in issues):
        engine.fill_round_meta(rows)
        issues += engine.validate(rows)

    scrim_rows, scrim_errors = s33.load() if os.path.exists(s33.DEFAULT_SOURCE) else ([], [])
    issues += [engine.Issue("error", f"3v3 {message}") for message in scrim_errors]

    excluded_rows, excluded_issues = read_excluded()
    issues += [engine.Issue("error", f"excluded.csv {i.message}") for i in excluded_issues]
    counted = {(r.round, r.nickname.lower()) for r in rows}
    issues += [engine.Issue("error", f"{r.nickname}: matches.csv와 excluded.csv에 모두 있습니다", r.round)
               for r in excluded_rows if (r.round, r.nickname.lower()) in counted]

    errors = [i for i in issues if i.level == "error"]
    warnings = [i for i in issues if i.level == "warning"]
    for i in errors + warnings:
        where = f"라운드 {i.round}: " if i.round is not None else ""
        print(f"{'오류' if i.level == 'error' else '경고'} - {where}{i.message}")
    if errors or (args.strict and warnings):
        print(f"\n⛔ 오류 {len(errors)}건, 경고 {len(warnings)}건. 아무 파일도 만들지 않았습니다.")
        return 1

    stray = sorted({rnd for rnd, _d in read_round_dates()} - {r.round for r in rows})
    if stray:
        print(f"경고 - rounds.csv에 경기 기록이 없는 라운드가 있습니다 (무시됨): {stray[:10]}")
    result = engine.compute(rows)
    rounds = len({r.round for r in rows})
    print(f"\n✅ 검증 통과: {rounds}개 라운드, {len(rows)}행, 선수 {len(result.players)}명"
          f" (경고 {len(warnings)}건, 계산 제외 라운드 {len(result.skipped_rounds)}개 {result.skipped_rounds[:10] or ''})")
    print(f"✅ 3v3: {len(s33.by_game(scrim_rows))}판, {len(scrim_rows)}행")
    if args.check:
        return 0

    if args.push and os.path.abspath(args.source) != os.path.abspath(DEFAULT_SOURCE):
        print("⚠ --push는 기본 원본(data/source/matches.csv)에서만 쓸 수 있습니다.")
        return 1
    target_dir = HERE if args.publish else args.out
    sid, part = insight.season_parts(rows)[-1]  # 사이트에 보이는 ELO는 시즌별이므로 최신 시즌의 변화를 보여 준다
    print_diff(read_previous_elos(os.path.join(target_dir, "seasonboard.csv"), sid), engine.compute(part),
               f"{'현재 웹용' if args.publish else '이전 결과'} Season {sid}")
    try:
        write_web_csvs(target_dir, rows, result, scrim_rows=scrim_rows)
    except FileLockedError as e:
        print(f"\n⚠ {e}")
        print("   엑셀 등에서 열려 있으면 닫고, OneDrive 동기화가 끝난 뒤 다시 실행하세요. 파일은 하나도 바꾸지 않았고 커밋/푸시도 하지 않았습니다.")
        return 1
    print(f"\n✅ {', '.join(WEB_FILES)} 생성: {target_dir}")

    if args.push:
        last_round = max(r.round for r in rows)
        return git_publish(args.message or f"data: 리더보드 갱신 (라운드 {last_round}까지)", args.yes)
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
