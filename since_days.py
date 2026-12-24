#!/usr/bin/env python3
"""前回チェックした日時から、今回調べる日数を決める（前回の分と少し重ねる）。

  since_days.py 前回.json 既定の日数
前回の一覧がない・失敗していたときは既定の日数を出す。
"""
import datetime
import json
import sys

prev_path, default = sys.argv[1], int(sys.argv[2])
try:
    with open(prev_path, encoding="utf-8") as f:
        prev = json.load(f)
    when = datetime.datetime.fromisoformat(prev["checked_at"])
    if prev.get("error"):
        raise ValueError
    if when.tzinfo is None:
        when = when.replace(tzinfo=datetime.timezone.utc)
    # メールサーバーの検索は「日付」単位なので、前日分から重ねて調べる
    days = (datetime.datetime.now(datetime.timezone.utc) - when).days + 2
    print(max(2, min(days, 365)))
except (OSError, ValueError, KeyError, TypeError, AttributeError):
    print(default)
