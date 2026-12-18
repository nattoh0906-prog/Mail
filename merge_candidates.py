#!/usr/bin/env python3
"""アプリが読む候補一覧（candidates/<サービス>.json）を前回の一覧とつなぎ合わせる。

  削除のあと:   merge_candidates.py prune 前回.json 出力.json UID,UID,...
      前回の一覧から削除したメールだけを取り除く（メールボックス全体を調べ直さないので速い）。

  チェックのあと: merge_candidates.py keep-old 前回.json 今回.json 日数
      今回は直近「日数」分しか調べていないので、それより古い前回の候補を残して足す。
"""
import datetime
import json
import sys


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def save(path, data):
    data["items"].sort(key=lambda m: m.get("date") or "", reverse=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)


def prune(prev_path, out_path, uids):
    prev = load(prev_path)
    if not prev or prev.get("error"):
        return False  # 前回の一覧が使えないときは、呼び出し側で調べ直す
    gone = {u for u in uids.split(",") if u}
    prev["items"] = [m for m in prev.get("items", []) if m.get("uid") not in gone]
    save(out_path, prev)
    return True


def keep_old(prev_path, new_path, days):
    new, prev = load(new_path), load(prev_path)
    if not new or new.get("error") or not prev or prev.get("error") or days <= 0:
        return
    cutoff = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days)
    seen = {(m.get("folder"), m.get("uid")) for m in new["items"]}
    for m in prev.get("items", []):
        try:
            when = datetime.datetime.fromisoformat(m.get("date") or "")
        except ValueError:
            continue
        if when.tzinfo is None:
            when = when.replace(tzinfo=datetime.timezone.utc)
        if when < cutoff and (m.get("folder"), m.get("uid")) not in seen:
            new["items"].append(m)
    save(new_path, new)


if __name__ == "__main__":
    mode = sys.argv[1]
    if mode == "prune":
        sys.exit(0 if prune(sys.argv[2], sys.argv[3], sys.argv[4]) else 1)
    elif mode == "keep-old":
        keep_old(sys.argv[2], sys.argv[3], int(sys.argv[4] or 0))
    else:
        sys.exit("mode は prune か keep-old です")
