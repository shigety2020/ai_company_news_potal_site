#!/usr/bin/env python3
"""号のファイルに無い X 推定費用（cost.x_usd）を、手元で補う（通信しない・commit しない）。

使い方（リポジトリの直下で）:
  # 既定は更新後の JSON を表示するだけ
  python3 scripts/daily/backfill_cost.py 2027-01-03 1.4350
  # Actions のログの [費用] の行から読む
  python3 scripts/daily/backfill_cost.py --log-line '[費用] 2027-01-03: X 読み取り ... 推定 $1.4350 | ...'
  # 標準入力から読む（Actions のログをそのまま渡してよい）
  python3 scripts/daily/backfill_cost.py 2027-01-03 --stdin < actions.log
  # 確かめたら --write を付けて data/YYYY-MM-DD.json に書き、develop 向けの PR を出す
  python3 scripts/daily/backfill_cost.py 2027-01-03 1.4350 --write

もっと簡単な方法: config/x-budget.json の spent_usd_as_of を、cost が欠けている最後の日の
終わりまでの合計額に書き換えればよい（複数の日の号を直さずに済む）。
"""
import argparse
import datetime as dt
import glob
import json
import math
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import collect as C

LINE = re.compile(
    r"\[費用\] ([0-9]{4}-[0-9]{2}-[0-9]{2}): "
    r"(?:X 読み取り [0-9,]+件（ユーザー [0-9,]+・メディア [0-9,]+） 推定 \$([0-9]+(?:\.[0-9]+)?)"
    r"|(X 読み取り なし（X を使わない収集）))"
)


def parse_date(s):
    if not isinstance(s, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", s):
        raise ValueError(f"日付は YYYY-MM-DD で指定してください: {s}")
    try:
        dt.date.fromisoformat(s)
    except ValueError:
        raise ValueError(f"存在しない日付です: {s}") from None
    return s


def parse_amount(s):
    if not isinstance(s, str) or not re.fullmatch(r"\$?[0-9]+(?:\.[0-9]+)?", s.strip()):
        raise ValueError(f"金額は 0 以上の数（USD）で指定してください: {s}")
    v = float(s.strip().lstrip("$"))
    if not math.isfinite(v):
        raise ValueError("金額が大きすぎます")
    return v


def parse_log(text, date=None):
    """ログから (日付, X 推定費用)。OpenAI の推定費用は読まない。"""
    found = []
    for m in LINE.finditer(text or ""):
        day = parse_date(m.group(1))
        if date is None or day == date:
            found.append((day, 0.0 if m.group(3) else parse_amount(m.group(2))))
    unique = list(dict.fromkeys(found))
    if not unique:
        raise ValueError("該当する [費用] の行（X 読み取り ... 推定 $...）が見つかりません")
    if len(unique) > 1:
        shown = "、".join(d + " USD " + str(v) for d, v in unique)
        raise ValueError(f"異なる [費用] の行が複数あります。実際に号を作った実行の 1 行だけを渡してください: {shown}")
    return unique[0]


def updated_issue(date, amount, data_dir=None, overwrite=False):
    """(ファイルのパス, 更新後の号)。書き込みはしない。"""
    parse_date(date)
    data_dir = C.DATA if data_dir is None else data_dir
    path = os.path.join(data_dir, f"{date}.json")
    if not os.path.isfile(path):
        raise ValueError(f"号のファイルがありません: {path}。毎朝の号は main に入るので、main から取り込んでください。"
                         "号自体が作られていない日は、config/x-budget.json の spent_usd_as_of で補ってください")
    with open(path, encoding="utf8") as f:
        d = json.load(f)
    if not isinstance(d, dict) or d.get("date") != date:
        raise ValueError(f"号の日付がファイル名と一致しません: {path}")
    old = d.get("cost")
    if "cost" in d and old != {"x_usd": amount} and not overwrite:
        raise ValueError(f"すでに cost があります: {old}。置き換えるときは --overwrite を付けてください")
    seen = set()
    for f in glob.glob(os.path.join(data_dir, "2*.json")):
        if os.path.basename(f) == f"{date}.json":
            continue
        with open(f, encoding="utf8") as fh:
            other = json.load(fh)
        seen |= {i["url"] for i in other.get("items", [])}
        if other.get("featured"):
            seen.add(other["featured"]["url"])
    new = dict(d)
    new["cost"] = {"x_usd": amount}
    errs = C.validate(new, seen, allow_legacy_featured=True)
    if errs:
        before = C.validate(d, seen, allow_legacy_featured=True)
        added = [e for e in errs if e not in before or "cost" in e]
        if added:
            raise ValueError("検証エラー: " + "; ".join(added[:5]))
        print("注意: 元からある検証エラーがあります（cost 以外）: " + "; ".join(errs[:5]), file=sys.stderr)
    return path, new


def main(argv=None, stdin=None):
    ap = argparse.ArgumentParser(description="号のファイルに X 推定費用 cost.x_usd を補う（通信なし）")
    ap.add_argument("date", nargs="?", help="YYYY-MM-DD（ログから読むときは省略可）")
    ap.add_argument("usd", nargs="?", help="その日の X 推定費用（USD）")
    src = ap.add_mutually_exclusive_group()
    src.add_argument("--log-line", help="Actions の [費用] の行")
    src.add_argument("--stdin", action="store_true", help="標準入力からログを読む")
    ap.add_argument("--write", action="store_true", help="手元の data/YYYY-MM-DD.json に書く（既定は表示だけ）")
    ap.add_argument("--overwrite", action="store_true", help="すでにある cost を置き換える")
    ap.add_argument("--data-dir", help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    try:
        date = parse_date(a.date) if a.date else None
        if a.log_line is not None or a.stdin:
            if a.usd is not None:
                raise ValueError("金額とログはどちらか一方だけを指定してください")
            text = a.log_line if a.log_line is not None else (sys.stdin if stdin is None else stdin).read()
            date, amount = parse_log(text, date)
        else:
            if date is None or a.usd is None:
                raise ValueError("日付と金額、または --log-line / --stdin を指定してください")
            amount = parse_amount(a.usd)
        path, d = updated_issue(date, amount, a.data_dir, a.overwrite)
        text = json.dumps(d, ensure_ascii=False, indent=2) + chr(10)
        if a.write:
            with open(path, "w", encoding="utf8") as f:
                f.write(text)
            print(f"{path} に cost.x_usd = {amount} を書きました。確かめてから develop 向けの PR を出してください",
                  file=sys.stderr)
        else:
            sys.stdout.write(text)
        return 0
    except (ValueError, OSError, KeyError, TypeError) as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
