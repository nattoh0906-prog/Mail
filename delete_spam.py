#!/usr/bin/env python3
"""BIGLOBE メールの迷惑メールフォルダを IMAP で確認・削除するスクリプト。

Python 3.8 以上の標準ライブラリだけで動きます（追加インストール不要）。

使い方:
    python3 delete_spam.py --list-folders      # フォルダ一覧を表示
    python3 delete_spam.py                     # 迷惑メールを一覧表示（削除しない）
    python3 delete_spam.py --delete            # 確認してから削除
    python3 delete_spam.py --delete --older-than 7   # 7日より前の分だけ削除
"""

import argparse
import base64
import datetime
import email
import getpass
import imaplib
import os
import re
import sys
from email.header import decode_header, make_header

IMAP_HOST = "imap.biglobe.ne.jp"
IMAP_PORT = 993

# 自動判定で迷惑メールフォルダとみなす名前（大文字小文字は無視）
SPAM_FOLDER_HINTS = ["迷惑メール", "迷惑", "spam", "junk", "bulk"]


# ---------------------------------------------------------------------------
# IMAP のフォルダ名は「修正 UTF-7」(RFC 3501) で表されるので変換関数を用意する
# ---------------------------------------------------------------------------
def imap_utf7_decode(name: str) -> str:
    out, i = [], 0
    while i < len(name):
        c = name[i]
        if c == "&":
            j = name.index("-", i)
            chunk = name[i + 1 : j]
            if chunk == "":
                out.append("&")
            else:
                b64 = chunk.replace(",", "/")
                b64 += "=" * (-len(b64) % 4)
                out.append(base64.b64decode(b64).decode("utf-16-be"))
            i = j + 1
        else:
            out.append(c)
            i += 1
    return "".join(out)


def imap_utf7_encode(name: str) -> str:
    out, buf = [], []

    def flush():
        if buf:
            b = base64.b64encode("".join(buf).encode("utf-16-be")).decode("ascii")
            out.append("&" + b.rstrip("=").replace("/", ",") + "-")
            buf.clear()

    for c in name:
        if 0x20 <= ord(c) <= 0x7E:
            flush()
            out.append("&-" if c == "&" else c)
        else:
            buf.append(c)
    flush()
    return "".join(out)


LIST_RE = re.compile(r'\((?P<flags>[^)]*)\) (?P<delim>"[^"]*"|NIL) (?P<name>.+)')


def list_folders(conn):
    typ, data = conn.list()
    if typ != "OK":
        raise RuntimeError("フォルダ一覧を取得できませんでした")
    folders = []
    for raw in data:
        if raw is None:
            continue
        line = raw.decode("ascii", "replace") if isinstance(raw, bytes) else str(raw)
        m = LIST_RE.match(line)
        if not m:
            continue
        name = m.group("name").strip()
        if name.startswith('"') and name.endswith('"'):
            name = name[1:-1].replace('\\"', '"').replace("\\\\", "\\")
        folders.append((m.group("flags"), name))
    return folders


def find_spam_folder(folders):
    # 1. サーバーが \Junk 属性を付けているフォルダを優先
    for flags, raw in folders:
        if "\\junk" in flags.lower():
            return raw
    # 2. 名前で推測
    for hint in SPAM_FOLDER_HINTS:
        for _flags, raw in folders:
            if hint.lower() in imap_utf7_decode(raw).lower():
                return raw
    return None


def decode_str(value) -> str:
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value)))
    except Exception:
        return str(value)


def quote(raw_name: str) -> str:
    return '"' + raw_name.replace("\\", "\\\\").replace('"', '\\"') + '"'


def main():
    p = argparse.ArgumentParser(description="BIGLOBE の迷惑メールを確認・削除します")
    p.add_argument("--user", default=os.environ.get("BIGLOBE_USER"),
                   help="メールアドレス（環境変数 BIGLOBE_USER でも可）")
    p.add_argument("--folder", help="対象フォルダ名（省略時は自動判定）")
    p.add_argument("--list-folders", action="store_true", help="フォルダ一覧を表示して終了")
    p.add_argument("--delete", action="store_true", help="実際に削除する（指定しなければ一覧表示のみ）")
    p.add_argument("--older-than", type=int, metavar="日数",
                   help="指定した日数より前に届いたメールだけを対象にする")
    p.add_argument("--yes", action="store_true", help="削除前の確認を省略する")
    p.add_argument("--show", type=int, default=30, help="一覧に表示する最大件数（既定 30）")
    args = p.parse_args()

    user = args.user or input("メールアドレス: ").strip()
    password = os.environ.get("BIGLOBE_PASSWORD") or getpass.getpass("メールパスワード: ")

    print(f"{IMAP_HOST} に接続中...")
    conn = imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT)
    try:
        try:
            conn.login(user, password)
        except imaplib.IMAP4.error as e:
            print(f"ログインに失敗しました: {e}")
            print("メールアドレスと「メールパスワード」（BIGLOBE ID のパスワードとは別の場合あり）を確認してください。")
            return 1

        folders = list_folders(conn)

        if args.list_folders:
            print("フォルダ一覧:")
            for flags, raw in folders:
                print(f"  {imap_utf7_decode(raw)}    [{flags}]")
            return 0

        if args.folder:
            target = imap_utf7_encode(args.folder)
        else:
            target = find_spam_folder(folders)
            if target is None:
                print("迷惑メールフォルダが見つかりませんでした。--list-folders で確認し、--folder で指定してください。")
                return 1
        target_name = imap_utf7_decode(target)

        typ, _ = conn.select(quote(target), readonly=not args.delete)
        if typ != "OK":
            print(f"フォルダ「{target_name}」を開けませんでした。")
            return 1

        criteria = ["ALL"]
        if args.older_than is not None:
            since = datetime.date.today() - datetime.timedelta(days=args.older_than)
            criteria = ["BEFORE", since.strftime("%d-%b-%Y")]

        typ, data = conn.uid("SEARCH", None, *criteria)
        uids = data[0].split() if typ == "OK" and data and data[0] else []

        cond = f"（{args.older_than}日より前）" if args.older_than is not None else ""
        print(f"\nフォルダ「{target_name}」{cond}: {len(uids)} 件")
        if not uids:
            return 0

        shown = uids[-args.show:] if args.show > 0 else []
        if shown:
            typ, msgs = conn.uid("FETCH", b",".join(shown).decode(),
                                 "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
            print("-" * 70)
            for part in msgs:
                if not isinstance(part, tuple):
                    continue
                h = email.message_from_bytes(part[1])
                print(f"日付: {decode_str(h.get('Date'))}")
                print(f"差出人: {decode_str(h.get('From'))}")
                print(f"件名: {decode_str(h.get('Subject'))}")
                print("-" * 70)
            if len(uids) > len(shown):
                print(f"（ほか {len(uids) - len(shown)} 件は省略）")

        if not args.delete:
            print("\n※ 確認のみです。削除するには --delete を付けて実行してください。")
            return 0

        if not args.yes:
            ans = input(f"\n「{target_name}」の {len(uids)} 件を完全に削除します。よろしいですか？ [y/N]: ")
            if ans.strip().lower() not in ("y", "yes"):
                print("中止しました。")
                return 0

        for i in range(0, len(uids), 500):
            batch = b",".join(uids[i:i + 500]).decode()
            conn.uid("STORE", batch, "+FLAGS.SILENT", r"(\Deleted)")
        conn.expunge()
        print(f"{len(uids)} 件を削除しました。")
        return 0
    finally:
        try:
            conn.logout()
        except Exception:
            pass


if __name__ == "__main__":
    sys.exit(main())
