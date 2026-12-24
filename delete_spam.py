#!/usr/bin/env python3
"""迷惑メールを IMAP で探して、確認してから削除（または移動）するスクリプト。

Python 3.8 以上の標準ライブラリだけで動きます（追加インストール不要）。

主な使い方:
  # BIGLOBE: 件名に [spam] が付いたメールを探す（受信箱）
  python3 delete_spam.py --subject "[spam]"
  python3 delete_spam.py --subject "[spam]" --delete

  # iPhone 標準メールで使っているアカウント（例: iCloud）から迷惑メールらしいものを探す
  python3 delete_spam.py --provider icloud --detect
  python3 delete_spam.py --provider icloud --detect --move-to junk

  # 迷惑メールフォルダの中身を確認・削除
  python3 delete_spam.py
  python3 delete_spam.py --delete

  # フォルダ一覧
  python3 delete_spam.py --list-folders

--delete や --move-to を付けない限り、何も変更しません（一覧表示のみ）。
"""

import argparse
import base64
import datetime
import email
import email.utils
import getpass
import html
import imaplib
import ipaddress
import os
import re
import ssl
import sys
import unicodedata
from email.header import decode_header
from urllib.parse import urlparse

# ---------------------------------------------------------------------------
# メールサービスごとの接続先
# ---------------------------------------------------------------------------
PROVIDERS = {
    "biglobe": ("mail.biglobe.ne.jp", 993,
                "メールパスワード（BIGLOBE ID のパスワードとは別の場合あり）"),
    "icloud": ("imap.mail.me.com", 993,
               "App 用パスワード（https://account.apple.com で作成。Apple アカウントの通常パスワードは使えません）"),
    "gmail": ("imap.gmail.com", 993,
              "アプリ パスワード（Google アカウントの 2 段階認証を有効にして作成）"),
    "softbank": ("imap.softbank.jp", 993,
                 "i.softbank.jp のパスワード（My SoftBank で確認・設定。ユーザー名もメールアドレスと違う場合あり）"),
    "yahoo": ("imap.mail.yahoo.co.jp", 993,
              "Yahoo! JAPAN のパスワード（メール設定で IMAP を有効にしておく）"),
}

# 自動判定で迷惑メールフォルダとみなす名前（大文字小文字は無視）
SPAM_FOLDER_HINTS = ["迷惑メール", "迷惑", "junk", "spam", "bulk"]
# --all-folders のときに対象外にするフォルダ
SKIP_FOLDER_FLAGS = ["\\trash", "\\sent", "\\drafts", "\\noselect", "\\nonexistent"]
SKIP_FOLDER_HINTS = ["ゴミ箱", "削除済み", "送信済み", "下書き", "trash", "deleted", "sent", "draft"]

# ---------------------------------------------------------------------------
# 迷惑メール判定のルール
# ---------------------------------------------------------------------------
# 名前によく使われるブランド → 本物が使うドメイン
BRANDS = {
    "Amazon": (["amazon", "アマゾン", "prime会費", "prime料金", "prime月額", "プライム会費", "プライム特典", "プライム会員"], ["amazon.co.jp", "amazon.com", "amazon.jp"]),
    "楽天": (["楽天", "rakuten"], ["rakuten.co.jp", "rakuten.com", "rakuten-card.co.jp",
                                   "rakuten-bank.co.jp", "rakuten-sec.co.jp", "rakuten.ne.jp", "gnavi.co.jp"]),
    "Apple": (["apple", "icloud", "lcloud", "lcioud", "icioud", "アップル", "app store", "appleid"], ["apple.com", "icloud.com", "me.com", "appleid.com"]),
    "三井住友": (["三井住友", "smbc", "vpass"], ["smbc.co.jp", "smbc-card.com", "vpass.ne.jp",
                                              "smbc-fs.co.jp", "smbc-gp.co.jp"]),
    "三菱UFJ": (["三菱ufj", "mufg"], ["mufg.jp", "bk.mufg.jp", "cr.mufg.jp"]),
    "ゆうちょ": (["ゆうちょ", "japan post bank"], ["jp-bank.japanpost.jp", "jp-bank.jp"]),
    "日本郵便": (["日本郵便", "japan post"], ["japanpost.jp", "post.japanpost.jp"]),
    "PayPay": (["paypay"], ["paypay.ne.jp", "paypay-card.co.jp", "paypay-bank.co.jp", "mail.paypay.ne.jp"]),
    "au": (["au pay", "aupay", "auかんたん", "kddi"], ["au.com", "kddi.com", "auone.jp", "aupay.auone.jp"]),
    "ドコモ": (["docomo", "ドコモ"], ["docomo.ne.jp", "nttdocomo.co.jp", "smt.docomo.ne.jp",
                                    "netbk.co.jp", "d-card.jp", "dcard.docomo.ne.jp"]),
    "イープラス": (["イープラス", r"re:(?<![a-z])eplus", r"re:(?<![a-z0-9])e\+"], ["eplus.co.jp", "eplus.jp"]),
    "ソフトバンク": (["softbank", "ソフトバンク"], ["softbank.jp", "softbank.ne.jp", "softbank.co.jp"]),
    "メルカリ": (["mercari", "メルカリ"], ["mercari.com", "mercari.jp", "merpay.com"]),
    "JCB": (["jcb"], ["jcb.co.jp", "qa.jcb.co.jp", "ts3card.com", "tscubic.com"]),
    "VISA": (["visa"], ["visa.co.jp", "visa.com"]),
    "イオン": (["イオンカード", "イオン銀行", "aeon"], ["aeon.co.jp", "aeonbank.co.jp", "aeon.com", "aeonfinancial.co.jp"]),
    "エポス": (["エポス", "epos"], ["eposcard.co.jp", "0101.co.jp"]),
    "セゾン": (["セゾン", "saison"], ["saisoncard.co.jp", "saison.co.jp", "saisonid.com"]),
    "国税庁": (["国税庁", "e-tax", "税務署", "税務行政", "所得税"], ["nta.go.jp", "e-tax.nta.go.jp"]),
    "ETC": (["etc利用", "etcサービス", "etc利用照会"], ["etc-meisai.jp", "go-etc.jp", "w-nexco.co.jp",
                                                       "c-nexco.co.jp", "e-nexco.co.jp"]),
    "JR東日本": (["えきねっと", "えきネット", "eki-net", "jr東日本", "東日本旅客鉄道", "jreリワード", "jreポイント", "jrpoint", "jrポイント", "jrepoint"],
                 ["eki-net.com", "jreast.co.jp", "jrepoint.jp", "suicapoint.com", "mobilesuica.com"]),
    "バクラク": (["バクラク", "layerx"], ["layerx.jp", "layerx.co.jp", "bakuraku.jp"]),
    "ヤマト運輸": (["ヤマト運輸", "クロネコ"], ["kuronekoyamato.co.jp", "yamato-hd.co.jp"]),
    "佐川急便": (["佐川急便", "sagawa"], ["sagawa-exp.co.jp"]),
    "Microsoft": (["microsoft", "マイクロソフト", "outlook"], ["microsoft.com", "outlook.com",
                                                              "accountprotection.microsoft.com", "microsoftstoreemail.com"]),
    "Netflix": (["netflix", "ネットフリックス"], ["netflix.com"]),
    "BIGLOBE": (["biglobe", "ビッグローブ"], ["biglobe.ne.jp", "biglobe.co.jp"]),
    "デジタル庁": (["デジタル庁", "マイナポータル", "マイナンバー"], ["digital.go.jp", "myna.go.jp", "cao.go.jp"]),
    "ETCマイレージ": (["etcマイレージ"], ["smile-etc.jp"]),
    "協会けんぽ": (["協会けんぽ", "全国健康保険協会"], ["kyoukaikenpo.or.jp"]),
    "日本年金機構": (["年金機構", "ねんきん"], ["nenkin.go.jp"]),
    "U-NEXT": (["u-next", "unext", "ユーネクスト"], ["unext.jp", "unext.co.jp", "unext-info.jp"]),
    "Uber": (["uber"], ["uber.com"]),
    "Nintendo": (["nintendo", "任天堂"], ["nintendo.co.jp", "nintendo.net", "nintendo.com"]),
    "YouTube": (["youtube"], ["youtube.com", "google.com"]),
    "TikTok": (["tiktok"], ["tiktok.com", "tiktokv.com"]),
    "アメリカン・エキスプレス": (["americanexpress", "amex", "アメリカン・エキスプレス", "アメックス"],
                         ["americanexpress.com", "americanexpress.co.jp", "aexp.com"]),
    "SBI": (["sbi"], ["sbisec.co.jp", "sbishinseibank.co.jp", "netbk.co.jp", "sbigroup.co.jp"]),
    "東京電力": (["東京電力", "tepco"], ["tepco.co.jp"]),
    "東京ガス": (["東京ガス", "tokyogas", "tokyo-gas"], ["tokyo-gas.co.jp", "tokyo-gas.jp", "tokyogas.co.jp"]),
    "大阪ガス": (["大阪ガス", "osakagas"], ["osakagas.co.jp"]),
    "Mastercard": (["mastercard", "マスターカード"], ["mastercard.co.jp", "mastercard.com"]),
    "NHK": (["nhk", "受信料"], ["nhk.or.jp", "nhk-cs.jp", "nhk.jp"]),
    "Spotify": (["spotify"], ["spotify.com"]),
    "ANA": (["anaのマイレージ", "anaマイレージ", "全日空", "anaマイル", r"re:(?<![a-z])ana(?![a-z])"], ["ana.co.jp", "121.ana.co.jp"]),
    "JAL": (["jalマイレージ", "日本航空", "jalマイル"], ["jal.co.jp", "jal.com"]),
    "タカシマヤ": (["タカシマヤカード", "高島屋カード", "takashimaya-card"], ["takashimaya.co.jp", "takashimaya-card.co.jp"]),
    "ビューカード": (["ビューカード", "viewcard"], ["viewcard.co.jp", "jreast.co.jp", "viewsnet.jp"]),
    "オリコ": (["オリコ", "orico"], ["orico.co.jp"]),
    "ヨドバシ": (["ヨドバシ", "yodobashi"], ["yodobashi.com", "yodobashi.co.jp"]),
    "UCカード": (["ucカード", "uccard"], ["uccard.co.jp"]),
    "Instagram": (["instagram", "インスタグラム"], ["instagram.com", "facebookmail.com", "meta.com"]),
    "Facebook": (["facebook", "フェイスブック"], ["facebook.com", "facebookmail.com", "meta.com"]),
    "官公庁": (["厚生労働省", "総務省", "警察庁", "財務省", "法務省"], ["go.jp"]),
}

# 件名・本文によくある「あおり文句」
PHISHING_PHRASES = [
    r"アカウント.{0,6}(停止|ロック|制限|凍結|無効)",
    r"(ご)?利用.{0,4}(停止|制限)",
    r"本人確認",
    r"(お)?支払い?(情報|方法).{0,8}(更新|確認|変更)",
    r"(異常|不審|不正).{0,4}(ログイン|アクセス|利用)",
    r"(緊急|至急|重要なお知らせ)",
    r"\d+\s*時間以内",
    r"(未払い|未納|滞納)",
    r"(当選|高額|無料プレゼント|ポイント.{0,4}失効)",
    r"(確認|認証)が必要",
    r"(セキュリティ|安全).{0,6}(警告|強化)",
    r"(お荷物|配達).{0,10}(不在|お届けでき|保管)",
    r"(返金|還付)",
    r"要対応",
    r"ポイント.{0,12}(有効期限|失効|交換)",
    r"(登録情報|個人情報|登録内容).{0,8}(更新|確認)",
    r"(持ち戻り|保管期限|再配達)",
    r"(誤入金|振込先.{0,4}変更)",
    r"送電.{0,4}停止",
    r"(ご)?利用(可能)?枠",
    r"再発行",
    r"身に覚えのない",
    r"会員.{0,4}継続",
    r"未決済",
    r"休眠",
    r"二段階認証",
    r"情報確認.{0,2}手続",
    r"安心・?安全な(ご)?利用",
    r"(配送|お届け).{0,6}(保留|停止)",
    r"番号.{0,2}変更",
    r"トライアル.{0,10}(終了|期限)",
    r"期限が(近づ|迫)",
    r"【重要】",
    r"(ステータス|会員資格).{0,4}(更新|変更|停止)",
    r"契約内容.{0,6}確認",
    r"(設定|登録|手続き?)が完了して(おりません|いません)",
    r"荷物.{0,6}(配達|お届け).{0,4}(お知らせ|ご案内)",
    r"(ご購入|ご注文).{0,4}について",
    r"受取.{0,4}手続",
    # 昔からある出会い系・お金をあげます系
    r"(支援|詐欺).{0,6}(勝訴|賠償|返金|被害)",
    r"\d+\s*(億|千万|百万)円",
    r"\d+万円.{0,6}(受取|受け取|支援|振込|入金|進呈)",
    r"(セフレ|人妻|エロ|写メ|出会い|大人の関係|恋人.{0,4}見つか)",
    r"(副業|在宅.{0,4}(求人|ワーク)|稼げ)",
    r"(受給申請|ご入金(処理)?を受け付け)",
]

# 試験中のルール（点数を付けて結果を見るだけ。--trial のときだけ有効）
TRIAL = False
# 無料でサイトを作れるサービス。迷惑メールが使い捨てのリンク先によく使う
FREE_HOSTS = ["wixsite.com", "weebly.com", "webflow.io", "glitch.me", "pages.dev", "netlify.app",
              "vercel.app", "github.io", "firebaseapp.com", "web.app", "blogspot.com", "jimdofree.com",
              "000webhostapp.com", "carrd.co", "square.site", "mystrikingly.com", "wordpress.com",
              "framer.website", "notion.site", "gitbook.io", "herokuapp.com", "onrender.com"]

SHORTENERS = {"bit.ly", "tinyurl.com", "t.co", "is.gd", "ow.ly", "cutt.ly", "x.gd",
              "rb.gy", "t.ly", "shorturl.at", "goo.su", "00m.in"}
SUSPICIOUS_TLDS = {"top", "xyz", "icu", "cn", "buzz", "cyou", "sbs", "click", "rest",
                   "monster", "quest", "bond", "cfd", "lol", "work", "fit", "vip", "mom", "gq",
                   "shop", "online", "site", "store", "life", "live", "today", "asia", "cc", "ru"}

# 宅配・通販の本物の送信元（「配送」「お荷物」を名乗るメールがここ以外から来たら怪しい）
DELIVERY_LEGIT = ["kuronekoyamato.co.jp", "yamato-hd.co.jp", "sagawa-exp.co.jp", "japanpost.jp",
                  "amazon.co.jp", "amazon.com", "rakuten.co.jp", "yahoo.co.jp", "mercari.jp",
                  "mercari.com", "zozo.jp", "uniqlo.com", "yodobashi.com", "askul.co.jp", "lohaco.jp"]

# 個人のメールでよく使われるドメイン（ここからの個人名アドレスは普通）
PERSONAL_MAIL_DOMAINS = ["docomo.ne.jp", "ezweb.ne.jp", "au.com", "softbank.ne.jp", "i.softbank.jp",
                         "ymobile.ne.jp", "gmail.com", "icloud.com", "me.com", "mac.com", "yahoo.co.jp",
                         "ymail.ne.jp", "outlook.jp", "outlook.com", "hotmail.com", "hotmail.co.jp",
                         "live.jp", "biglobe.ne.jp", "nifty.com", "ocn.ne.jp", "so-net.ne.jp",
                         "rakuten.jp", "excite.co.jp", "jcom.zaq.ne.jp", "zoho.com", "proton.me"]
# 会社の「役割」アドレス（info@ など）に使われる単語
ROLE_WORDS = re.compile(r"(info|no-?reply|support|mail|news|order|shop|contact|service|admin|"
                        r"notice|magazine|reply|member|auto|system|center|desk|help)", re.I)

URL_RE = re.compile(r"https?://[^\s\"'<>()\[\]（）&]+", re.I)


# ---------------------------------------------------------------------------
# IMAP のフォルダ名は「修正 UTF-7」(RFC 3501) なので変換関数を用意する
# ---------------------------------------------------------------------------
def imap_utf7_decode(name: str) -> str:
    out, i = [], 0
    while i < len(name):
        c = name[i]
        if c == "&":
            j = name.index("-", i)
            chunk = name[i + 1:j]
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
        if isinstance(raw, tuple):  # 名前がリテラルで返ってきた場合
            raw = raw[0] + b'"' + raw[1].replace(b'"', b'\\"') + b'"'
        line = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
        m = LIST_RE.match(line)
        if not m:
            continue
        name = m.group("name").strip()
        if name.startswith('"') and name.endswith('"'):
            name = name[1:-1].replace('\\"', '"').replace("\\\\", "\\")
        folders.append((m.group("flags"), name))
    return folders


def find_spam_folder(folders):
    for flags, raw in folders:  # サーバーが \Junk 属性を付けているフォルダを優先
        if "\\junk" in flags.lower():
            return raw
    for hint in SPAM_FOLDER_HINTS:
        for _flags, raw in folders:
            if hint in imap_utf7_decode(raw).lower():
                return raw
    return None


def normal_folders(folders):
    result = []
    for flags, raw in folders:
        fl = flags.lower()
        name = imap_utf7_decode(raw).lower()
        if any(f in fl for f in SKIP_FOLDER_FLAGS) or "\\junk" in fl:
            continue
        if any(h in name for h in SKIP_FOLDER_HINTS + SPAM_FOLDER_HINTS):
            continue
        result.append(raw)
    return result


def quote(raw_name: str) -> str:
    return '"' + raw_name.replace("\\", "\\\\").replace('"', '\\"') + '"'


# ---------------------------------------------------------------------------
# メールの中身を扱う関数
# ---------------------------------------------------------------------------
def decode_str(value) -> str:
    if not value:
        return ""
    if isinstance(value, str):
        # 行の途中で折り返されて壊れたエンコード部分をつなぎ直す
        value = re.sub(r"(=\?[^?\s]+\?[bBqQ]\?[^?\s]*)\r?\n[ \t]+([^?\s]*\?=)", r"\1\2", value)
    try:
        parts = decode_header(value)
    except Exception:
        return str(value)
    out = []
    for text, cs in parts:
        if isinstance(text, str):
            out.append(text)
            continue
        # cs が None / unknown-8bit のときは、エンコードされずに日本語がそのまま入ったヘッダー
        tried = [cs] if cs and cs != "unknown-8bit" else []
        for c in tried + ["utf-8", "iso-2022-jp", "shift_jis", "euc-jp"]:
            try:
                out.append(text.decode(c))
                break
            except (LookupError, UnicodeDecodeError):
                continue
        else:
            out.append(text.decode("utf-8", "replace"))
    return "".join(out)


LOOKALIKE = str.maketrans({"0": "o", "1": "l", "3": "e", "4": "a", "5": "s", "$": "s", "@": "a"})

# 英字に見えるキリル文字・ギリシャ文字・小さい大文字（Amazоn の о、AᴍericanExpreꜱꜱ の ᴍ ꜱ など）
HOMOGLYPHS = str.maketrans({
    "а": "a", "в": "b", "е": "e", "к": "k", "м": "m", "н": "h", "о": "o", "р": "p", "с": "c",
    "т": "t", "у": "y", "х": "x", "і": "i", "ј": "j", "ѕ": "s", "ԁ": "d", "һ": "h", "ӏ": "l",
    "ԛ": "q", "ԝ": "w", "ɡ": "g",
    "α": "a", "β": "b", "ε": "e", "ι": "i", "κ": "k", "ν": "v", "ο": "o", "ρ": "p", "τ": "t",
    "υ": "u", "χ": "x",
    "ᴀ": "a", "ʙ": "b", "ᴄ": "c", "ᴅ": "d", "ᴇ": "e", "ꜰ": "f", "ɢ": "g", "ʜ": "h", "ɪ": "i",
    "ᴊ": "j", "ᴋ": "k", "ʟ": "l", "ᴍ": "m", "ɴ": "n", "ᴏ": "o", "ᴘ": "p", "ʀ": "r", "ꜱ": "s",
    "ᴛ": "t", "ᴜ": "u", "ᴠ": "v", "ᴡ": "w", "ʏ": "y", "ᴢ": "z",
})

# 見えない文字・文字の向きを変える制御文字（「⁦i‮duolC⁩」→ 画面では iCloud に見える）
INVISIBLE_RE = re.compile("[\u200b\u200c\u200e\u200f\u202a-\u202e\u2060-\u2069\ufeff\u00ad\u034f\u180e"
                          "\ufe00-\ufe0d\U000e0000-\U000e01ef]")
# 絵文字どうしをつなぐ以外の場所にある「ゼロ幅接合子」（日本語の文字の間に挟んでフィルターを避ける手口）
EMOJI = "\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\ufe0f"
STRAY_ZWJ_RE = re.compile(f"(?<![{EMOJI}])\u200d|\u200d(?![{EMOJI}])")
# 比較の前に取り除くだけの文字（絵文字の ⚠️ などに付く普通の記号。混ざっていても怪しくはない）
STRIP_RE = re.compile("[\u200d\ufe0e\ufe0f]")
# 文字に重ねる記号（J̲C̲B̲ の下線、Amazǒn の ˇ など）。日本語の濁点・半濁点は残す
COMBINING_RE = re.compile("[\u0300-\u036f\u1ab0-\u1aff\u1dc0-\u1dff\u20d0-\u20ff\ufe20-\ufe2f]")


def normalize(text: str) -> str:
    """全角→半角、小文字化、空白除去、0→o などの「似せ文字」を戻す（Ａｍａｚ０ｎ → amazon）。"""
    t = unicodedata.normalize("NFKC", STRIP_RE.sub("", INVISIBLE_RE.sub("", text)))
    t = COMBINING_RE.sub("", unicodedata.normalize("NFD", t))
    t = unicodedata.normalize("NFC", t).lower().translate(HOMOGLYPHS)
    t = re.sub(r"\s+", "", t)
    return t + "\n" + t.translate(LOOKALIKE)


def keyword_hit(keys, text: str) -> bool:
    """keys のどれかが text に含まれるか。"re:" で始まるものは正規表現として扱う。"""
    return any(re.search(k[3:], text) if k.startswith("re:") else k in text for k in keys)


# 件名でブランド名のすぐ後に来ても「なりすまし」ではない言葉（景品・キャンペーン・支払い方法の話）
BRAND_CONTEXT_RE = re.compile(r"^.?(ギフト|gift|商品券|ポイント|ジャンボ|ぐるなび|でもっと|でお得|が当た|キャンペーン|"
                              r"スーパーsale|sale|presents|会員さま限定|会員限定|ボーナス|払い|に交換|連携|×|x)")


def brand_in_subject(keys, text: str) -> bool:
    """件名にブランド名があり、それが景品やキャンペーンの話ではないか。"""
    for k in keys:
        pat = k[3:] if k.startswith("re:") else re.escape(k)
        for m in re.finditer(pat, text):
            before = text[max(0, m.start() - 1):m.start()]
            if before in ("×", "x") or BRAND_CONTEXT_RE.match(text[m.end():m.end() + 12]):
                continue
            return True
    return False


def domain_of(addr: str) -> str:
    return addr.rsplit("@", 1)[-1].lower().strip(" >.") if "@" in addr else ""


def domain_matches(domain: str, legit) -> bool:
    return any(domain == d or domain.endswith("." + d) for d in legit)


def tld_of(host: str) -> str:
    return host.rsplit(".", 1)[-1].lower() if "." in host else ""


def body_text(msg) -> str:
    texts = []
    for part in msg.walk():
        if part.get_content_maintype() != "text":
            continue
        try:
            payload = part.get_payload(decode=True) or b""
        except Exception:
            continue
        charset = part.get_content_charset() or "utf-8"
        for cs in (charset, "utf-8", "iso-2022-jp", "shift_jis", "euc-jp"):
            try:
                texts.append(payload.decode(cs))
                break
            except (LookupError, UnicodeDecodeError):
                continue
        else:
            texts.append(payload.decode("utf-8", "replace"))
    # 「&#x0005229;」のような文字参照で書いてフィルターをすり抜けるものがあるので元の文字に戻す
    return html.unescape("\n".join(texts))


# 🄰（U+1F130〜）や 🅰（U+1F170〜）のような囲み文字。普通の英字に読み替える
BOXED_RE = re.compile(r"[\U0001F130-\U0001F149\U0001F150-\U0001F169\U0001F170-\U0001F189\u24B6-\u24E9]")


def unbox(text: str) -> str:
    def one(m):
        c = ord(m.group(0))
        for start in (0x1F130, 0x1F150, 0x1F170):
            if start <= c < start + 26:
                return chr(ord("a") + c - start)
        return unicodedata.normalize("NFKC", m.group(0)).lower()
    return BOXED_RE.sub(one, text)


def link_hosts(text: str):
    hosts = set()
    text = unicodedata.normalize("NFKC", unbox(text))
    for url in URL_RE.findall(text):
        try:
            host = (urlparse(url).hostname or "").lower()
        except ValueError:
            continue
        if host:
            hosts.add(host)
    return hosts


def is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


# 実際に届いている本物のお知らせ（他社名を件名に出す・転送で認証が崩れるなど誤判定しやすいもの）。
# ドメインごと（先頭が @ でないもの）またはアドレス単位で指定。怪しいリンクがあるときは信用しない。
TRUSTED_SENDERS = [
    "ml.skylark.co.jp", "tabelog.com", "newsletter.tp-link.com", "timesclub.jp",
    "crashlytics.com", "g-plan.net", "mb.softbank.co.jp",
    "pub.autobacs.com", "satofull.co.jp", "ft.family.co.jp", "ra.smbc.co.jp", "mail.paypal.com",
    "list.nifty.co.jp", "au-cs.ezweb.ne.jp", "mail.nortonstore.jp", "jmb.jal.com", "komeda-sankaku.com",
    "mail@dominos.jp", "support@sakura.ad.jp", "olentry_sy@vpass.ne.jp", "paypay-customer@epark.jp",
]


# 正規の会社がよく使うメール配信サービスの送信ドメイン
ESP_ENVELOPE = ["cuenote.jp", "hml.jp", "mgzn.jp", "amazonses.com", "mpse.jp", "sendgrid.net",
                "mcsv.net", "mailchimpapp.net", "rsys.net", "exacttarget.com", "bme.jp", "blastmail.jp",
                "mkt.co.jp", "mailjet.com", "sparkpostmail.com", "mailgun.org", "postmarkapp.com",
                "salesforce.com", "marketo.org", "hubspotemail.net", "e-ml.jp", "magazine.co.jp", "eki-net.com"]


def is_trusted_sender(addr, from_domain):
    a = addr.lower()
    return any(a == t if "@" in t else domain_matches(from_domain, [t]) for t in TRUSTED_SENDERS)


# 英字と、それに似せて使われる数字・記号・別の文字
LOOK = {"o": "o0оοᴏ", "l": "l1|ӏ", "i": "i1íіι", "e": "e3еε", "a": "a4@аα", "s": "s5$ѕ", "c": "cс",
        "p": "pр", "x": "xх", "y": "yу", "k": "kк", "m": "mм", "n": "nп", "t": "tт", "b": "b8"}


def _obf_pattern(k):
    return re.compile("".join(f"[{re.escape(LOOK.get(c, c))}]" + r"[\s\u3000]?" for c in k)[:-len(r"[\s\u3000]?")])


OBF_PATTERNS = [(brand, k, _obf_pattern(k), legit) for brand, (keywords, legit) in BRANDS.items()
                for k in keywords if k.isascii() and k.isalpha() and len(k) >= 5]


def obfuscated_in_body(text, from_domain):
    """本文に、数字などで崩したブランド名があれば (ブランド, 実際の表記) を返す。"""
    for brand, k, pat, legit in OBF_PATTERNS:
        if from_domain and domain_matches(from_domain, legit):
            continue
        for m in pat.finditer(text):
            w = m.group(0)
            if re.sub(r"[\s\u3000]", "", w) != k:
                # 前後が英字でつながっている（別の単語の一部）ものは除く
                a, b = m.start(), m.end()
                if (a and text[a - 1].isascii() and text[a - 1].isalpha()) or \
                        (b < len(text) and text[b].isascii() and text[b].isalpha()):
                    continue
                return brand, w
    return None


def spam_score(msg):
    """迷惑メールらしさを点数にする。(点数, 理由のリスト) を返す。"""
    score, reasons = 0, []
    subject = decode_str(msg.get("Subject"))
    from_raw = decode_str(msg.get("From"))
    name, addr = email.utils.parseaddr(from_raw)
    from_domain = domain_of(addr)
    name_l = normalize(name)
    # 「Amazonギフト券が当たる」のような景品の話は、なりすましとは見なさない
    subject_l = re.sub(r"(amazon|アマゾン|apple|googleplay|itunes)(ギフト|gift)", "", normalize(subject))

    # 1. サーバーが既に迷惑メール判定している
    if (msg.get("X-Spam-Flag", "").strip().upper() == "YES"
            or re.search(r"\[(spam|meiwaku|迷惑)", subject_l)):
        score += 5
        reasons.append("サーバーが迷惑メールと判定済み")

    # 2. 送信元の認証失敗（なりすまし）
    auth = " ".join(str(v) for v in (msg.get_all("Authentication-Results") or [])).lower()
    rspf = " ".join(str(v).strip() for v in (msg.get_all("Received-SPF") or [])).lower()
    # 転送などで本物のメールでも失敗と記録されることがある。リンクが全部送信元自身のサイトなら軽く見る
    base = ".".join(from_domain.split(".")[-3:] if re.search(r"\.(co|ne|or|ac|go|ed|lg|gr)\.jp$", from_domain)
                    else from_domain.split(".")[-2:]) if from_domain else ""
    link_set = link_hosts(body_text(msg))
    own_links_only = bool(base) and bool(link_set) and all(h == base or h.endswith("." + base) for h in link_set)
    if "dmarc=fail" in auth:
        score += 1 if own_links_only else 3
        reasons.append("送信元の認証に失敗（DMARC）")
    elif re.search(r"spf=(fail|softfail)", auth) \
            or re.match(r"(fail|softfail)", rspf) or "dkim=fail" in auth:
        score += 1 if own_links_only else 2
        reasons.append("送信元の認証に失敗（SPF/DKIM）")

    # 2b. 差出人のドメインと、実際に送ってきたサーバーのドメインが違い、署名（DKIM）もない＝差出人を偽装
    m = re.search(r"smtp\.mailfrom=(?:[^@\s;]*@)?([\w.-]+)", auth)
    env_domain = m.group(1).lower() if m else ""
    env_base = ".".join(env_domain.split(".")[-2:])
    from_base2 = ".".join(from_domain.split(".")[-2:]) if from_domain else ""
    dkim_pass = "dkim=pass" in auth
    spoof_known = False
    # 本物の会社が配信業者経由で送るときは、リンク先が自社サイトになっているので除く
    links_to_self = any(h == base or h.endswith("." + base) for h in link_set) if base else False
    # メール配信サービス（配信業者）経由や、送信元が別の有名企業ドメインのものは偽装とみなさない
    via_esp = domain_matches(env_domain, ESP_ENVELOPE) \
        or any(domain_matches(env_domain, lg) for _k, lg in BRANDS.values())
    if env_domain and from_domain and not dkim_pass and env_base != from_base2 and not links_to_self and not via_esp \
            and not env_domain.endswith(from_base2) and not from_domain.endswith(env_base):
        if any(domain_matches(from_domain, lg) for _k, lg in BRANDS.values()) \
                or domain_matches(from_domain, PERSONAL_MAIL_DOMAINS):
            score += 3
            spoof_known = True
            reasons.append(f"差出人を {from_domain} と偽装（実際は {env_domain} から送信）")
    # 2c. 送信元の認証が何もない（SPF も DKIM もなし）
    if "spf=none" in auth and "dkim=none" in auth and "spf=pass" not in auth and not spoof_known:
        score += 1
        reasons.append("送信元の認証がない（SPF・DKIM なし）")
    elif TRIAL and auth and "spf=pass" not in auth and "dkim=pass" not in auth \
            and not re.search(r"(spf|dkim|dmarc)=(fail|softfail)", auth) and not spoof_known:
        score += 1
        reasons.append("[試験] 送信元の認証が通っていない")

    # 3. 有名企業の名前を名乗っているのに、送信ドメインが本物と違う
    brand_hit = False
    # 送信元がどこかの有名企業の本物のドメイン（ソフトバンクが PayPay の話をする、など）なら名乗りの判定はしない
    known_company = bool(from_domain) and any(domain_matches(from_domain, lg) for _k, lg in BRANDS.values())
    for brand, (keywords, legit) in BRANDS.items():
        keys = [re.sub(r"\s+", "", k.lower()) for k in keywords]
        in_name = keyword_hit(keys, name_l)
        in_subject = brand_in_subject(keys, subject_l)
        if not (in_name or in_subject) or known_company:
            continue
        if from_domain and domain_matches(from_domain, legit):
            continue
        brand_hit = True
        if in_name:
            score += 4
            reasons.append(f"「{brand}」を名乗っているが送信元が {from_domain or '不明'}")
        else:
            score += 3
            reasons.append(f"件名に「{brand}」があるが送信元が {from_domain or '不明'}")
        break

    # 3b. ブランド名を全角や数字で崩して書いている（Ａｍａｚ０ｎ など。本物の会社はやらない）
    raw_all = name + "\n" + subject
    raw_l = re.sub(r"\s+", "", raw_all.lower())
    norm_all = normalize(raw_all)
    for brand, (keywords, legit) in BRANDS.items():
        if from_domain and domain_matches(from_domain, legit):
            continue
        ascii_keys = [re.sub(r"\s+", "", k.lower()) for k in keywords
                      if k.isascii() and len(k) >= 4 and not k.startswith("re:")]
        if any(k in norm_all and k not in raw_l for k in ascii_keys):
            score += 3
            reasons.append(f"「{brand}」の名前を全角や数字で崩して表記")
            break

    # 3b''. 本文でブランド名を数字やよく似た文字で崩している（Amaz0n、Rakut3n など。全角だけは対象外）
    body_raw = unicodedata.normalize("NFKC", INVISIBLE_RE.sub("", body_text(msg)[:8000])).lower()
    if not any("崩して表記" in r for r in reasons):
        hit = obfuscated_in_body(body_raw, from_domain)
        if hit:
            score += 3
            reasons.append(f"本文で「{hit[0]}」の名前を数字などで崩して表記（{hit[1]}）")

    # 3b'. 見えない文字を混ぜてフィルターをすり抜けようとしている
    if INVISIBLE_RE.search(name + subject) or STRAY_ZWJ_RE.search(name + subject):
        score += 3
        reasons.append("差出人名や件名に見えない文字を混ぜている")

    # 3c. アドレスの @ より前に別のドメイン名を埋め込んでいる（no-reply.layerx.jp@caifuzd.com など）
    local = addr.rsplit("@", 1)[0].lower() if "@" in addr else ""
    m = re.search(r"[a-z0-9-]+\.(?:co\.jp|ne\.jp|or\.jp|go\.jp|ac\.jp|jp|com|net|org)\b", local)
    if m and not from_domain.endswith(m.group(0)):
        score += 3
        reasons.append(f"アドレスに別のドメイン名（{m.group(0)}）を埋め込んでいる")

    # 3d. でたらめな文字列のドメイン（yejhryjxag.jiaozuocl.com など）
    labels = from_domain.split(".")[:-1]
    if any(len(l) >= 6 and re.search(r"[bcdfghjklmnpqrstvwxz]{5,}", l) for l in labels):
        score += 2
        reasons.append(f"でたらめな文字列のドメイン（{from_domain}）")

    # 3e. @ より前がでたらめな文字列（wcukhegmdr5z3dj9sk1u@ など）
    lp = local.replace(".", "").replace("_", "").replace("-", "")
    digits = sum(c.isdigit() for c in lp)
    letters = sum(c.isalpha() for c in lp)
    flips = len(re.findall(r"(?<=\d)[a-z]|(?<=[a-z])\d", lp))
    raw_local = addr.rsplit("@", 1)[0] if "@" in addr else ""
    mixed_case = (sum(c.isupper() for c in raw_local) >= 2 and sum(c.islower() for c in raw_local) >= 2
                  and any(c.isdigit() for c in raw_local) and len(raw_local) >= 7
                  and not re.fullmatch(r"[A-Z][a-z]+[A-Z][a-z]+\d*", raw_local))
    parts = [x for x in re.split(r"[-._+]", local) if x]
    def gibberish(x):
        d, l = sum(c.isdigit() for c in x), sum(c.isalpha() for c in x)
        f = len(re.findall(r"(?<=\d)[a-z]|(?<=[a-z])\d", x))
        return (len(x) >= 10 and d >= 3 and l >= 4 and f >= 3) or re.search(r"[bcdfghjklmnpqrstvwxyz]{5,}", x)
    rewritten = "_at_" in local  # 転送サービスが書き換えたアドレス（no_reply_at_example_co_jp_xxxx）
    if not rewritten and (any(gibberish(x) for x in parts) or mixed_case):
        score += 2
        reasons.append("でたらめな文字列のアドレス")

    # 3f. 使い捨てのサブドメイン（k88.xxx.tokyo、9b18.xxx.com、vy5agc.xxx.com など）
    labels_all = from_domain.split(".")
    # co.jp や com.au のような 2 段の末尾なら、会社名の部分を除いて 4 段以上のときだけ見る
    two_level = re.search(r"\.(co|ne|or|ac|go|ed|lg|gr|ad|com|net|org)\.[a-z]{2}$", from_domain)
    if len(labels_all) >= (4 if two_level else 3):
        first = labels_all[0]
        if 2 <= len(first) <= 8 and re.search(r"\d", first) and re.search(r"[a-z]", first) \
                and not known_company \
                and not re.fullmatch(r"(mail|mta|mx|smtp|send|sender|news|mag|bounce|ma|ml|em|m|e)\d+", first):
            score += 2
            reasons.append(f"使い捨てのような送信元（{from_domain}）")

    # 3g. 個人名のようなアドレスで、会社・自治体・学校などのドメインから届いている
    #     （乗っ取られたアカウントからの送信によくある：shawshank-1994@bousai.city.kyoto.lg.jp など）
    if local and not known_company and not domain_matches(from_domain, PERSONAL_MAIL_DOMAINS) \
            and not ROLE_WORDS.search(local):
        personal = (re.search(r"[a-z]{3,}", local) and re.search(r"\d{3,}", local)) \
            or len(re.findall(r"[-._]", local)) >= 2
        if personal:
            if re.search(r"\.(lg|ed|go|ac|or)\.jp$", from_domain) \
                    or re.search(r"(blog|hatena|sakura|jimdo|wix|ameba)", from_domain):
                score += 2
            else:
                score += 1
            reasons.append(f"個人名のようなアドレスが {from_domain} から届いている")

    # 3i. 宅配・配送業者を名乗るが、送信元が宅配会社や大手通販ではない
    if (re.search(r"(配送|配達|お荷物|お届け|荷物|宅配)", name) or re.search(r"(配達|荷物|宅配便|ご不在)", subject)) \
            and from_domain \
            and not domain_matches(from_domain, DELIVERY_LEGIT) and not brand_hit and not known_company:
        score += 2
        reasons.append(f"配送の連絡を名乗るが送信元が {from_domain}")


    # 3k. 何階層もある使い捨てのような送信元（png.2lsb.x.super.chance.time.co など）
    sub_labels = labels_all[:-3] if two_level else labels_all[:-2]
    codey = any((len(l) <= 6 and re.search(r"\d", l)) or len(l) <= 2 for l in sub_labels
                if not re.fullmatch(r"(mail|mta|mx|smtp|send|sender|news|mag|bounce|ma|ml|em|m|e)\d+", l))
    if len(labels_all) - (1 if two_level else 0) >= 5 and codey and not known_company \
            and not domain_matches(from_domain, DELIVERY_LEGIT):
        score += 2
        reasons.append(f"何階層もある使い捨てのような送信元（{from_domain}）")

    # 3l. 件名が空、または意味のない数文字だけ（個人のアドレス以外から）
    if from_domain and not known_company and not domain_matches(from_domain, PERSONAL_MAIL_DOMAINS) \
            and re.fullmatch(r"\s*([A-Za-z0-9]{1,5})?\s*", subject):
        score += 4
        reasons.append("件名が空、または意味のない文字だけ")

    # 3h. 件名全体を < > で囲んでいる（最近の迷惑メールによくある形）
    if re.fullmatch(r"\s*[<〈《≪].*[>〉》≫]\s*", unicodedata.normalize("NFKC", subject)):
        score += 2
        reasons.append("件名全体を < > で囲んでいる（迷惑メールによくある形）")

    # 4. 表示名にメールアドレスが入っていて、実際のアドレスと違う
    m = re.search(r"[\w.+-]+@([\w-]+\.[\w.-]+)", name)
    if m and m.group(1).lower() != from_domain:
        score += 2
        reasons.append("表示名のアドレスと実際の送信元が違う")

    # 5. 返信先が送信元と別ドメイン
    _rn, reply_addr = email.utils.parseaddr(decode_str(msg.get("Reply-To")))
    reply_domain = domain_of(reply_addr)
    if reply_domain and from_domain and reply_domain != from_domain \
            and not reply_domain.endswith("." + from_domain) \
            and not from_domain.endswith("." + reply_domain):
        score += 1
        reasons.append(f"返信先が別ドメイン（{reply_domain}）")

    # 6. あおり文句
    text = body_text(msg)
    haystack = unicodedata.normalize("NFKC", subject + "\n" + text[:5000])
    hits = [p for p in PHISHING_PHRASES if re.search(p, haystack)]
    if hits:
        pts = min(len(hits), 3)
        score += pts
        sample = re.search(hits[0], haystack).group(0)
        reasons.append(f"あおり文句（「{sample}」など {len(hits)} 種類）")

    # 3j. 送信元の認証に失敗しているうえ、本文で有名企業を名乗っている、あおり文句もある（偽の領収書など）
    auth_failed = "dmarc=fail" in auth or re.search(r"(spf|dkim)=(fail|softfail)", auth) \
        or re.match(r"(fail|softfail)", rspf)
    if hits and auth_failed and not brand_hit and from_domain and not known_company:
        head = normalize(body_text(msg)[:1500])
        for brand, (keywords, legit) in BRANDS.items():
            keys = [re.sub(r"\s+", "", k.lower()) for k in keywords
                    if not k.startswith("re:") and len(k) >= 4 or not k.isascii()]
            if keyword_hit(keys, head):
                score += 2
                reasons.append(f"本文で「{brand}」を名乗っているが送信元が {from_domain}")
                break

    # 7. リンク先
    hosts = link_hosts(text)
    raw_urls = re.findall(r"https?://\S{0,200}", text)
    if any(BOXED_RE.search(u) for u in raw_urls):
        score += 3
        reasons.append("リンク先を特殊な文字（🄰 など）で崩して表記")
    by_tld = {}
    for h in hosts:
        if not is_ip(h) and "." in h:
            by_tld.setdefault(tld_of(h), set()).add(".".join(h.split(".")[-2:]))
    junk = [t for t, d in by_tld.items() if len(d) >= 5 and t not in ("com", "jp", "net", "org")]
    if junk:
        score += 2
        reasons.append(f"関係のないリンクを大量に埋め込んでいる（.{junk[0]} が {len(by_tld[junk[0]])} 個）")
    if TRIAL:
        free = sorted(h for h in hosts if domain_matches(h, FREE_HOSTS) and h.count(".") >= 2
                      and re.search(r"\d", h.split(".")[0]) and re.search(r"[a-z]", h.split(".")[0]))
        if free:
            score += 2
            reasons.append(f"[試験] 無料サイトの使い捨てのようなリンク（{free[0]}）")
    if any(is_ip(h) for h in hosts):
        score += 2
        reasons.append("IP アドレス直のリンク")
    if hosts & SHORTENERS:
        score += 1
        reasons.append("短縮 URL のリンク")
    bad_tld = {h for h in hosts | ({from_domain} if from_domain else set())
               if tld_of(h) in SUSPICIOUS_TLDS}
    if bad_tld:
        score += 2
        reasons.append(f"怪しいドメイン（{', '.join(sorted(bad_tld)[:3])}）")

    link_bad = bad_tld or hosts & SHORTENERS or any(is_ip(h) for h in hosts)
    if from_domain and is_trusted_sender(addr, from_domain) and not link_bad:
        return 0, []

    return score, reasons


# ---------------------------------------------------------------------------
# IMAP 操作
# ---------------------------------------------------------------------------
UID_RE = re.compile(rb"UID (\d+)")


def fetch(conn, uids, items, batch=100):
    """uid → 取得したバイト列 の辞書を返す。"""
    result = {}
    for i in range(0, len(uids), batch):
        chunk = b",".join(uids[i:i + batch]).decode()
        typ, data = conn.uid("FETCH", chunk, f"(UID {items})")
        if typ != "OK":
            continue
        for part in data:
            if isinstance(part, tuple):
                m = UID_RE.search(part[0])
                if m:
                    result[m.group(1)] = part[1]
    return result


def search(conn, args):
    criteria = []
    if args.days:  # 0 は「全期間」
        since = datetime.date.today() - datetime.timedelta(days=args.days)
        criteria += ["SINCE", since.strftime("%d-%b-%Y")]
    if args.older_than is not None:
        before = datetime.date.today() - datetime.timedelta(days=args.older_than)
        criteria += ["BEFORE", before.strftime("%d-%b-%Y")]
    typ, data = conn.uid("SEARCH", None, *(criteria or ["ALL"]))
    return data[0].split() if typ == "OK" and data and data[0] else []


def summarize(msg):
    return (decode_str(msg.get("Date")), INVISIBLE_RE.sub("", decode_str(msg.get("From"))),
            INVISIBLE_RE.sub("", decode_str(msg.get("Subject"))))


def scan_folder(conn, raw_folder, mode, args):
    """対象メールを探して [(uid, (日付, 差出人, 件名), 理由)] を返す。"""
    typ, _ = conn.select(quote(raw_folder), readonly=True)
    if typ != "OK":
        print(f"  フォルダ「{imap_utf7_decode(raw_folder)}」を開けませんでした。")
        return []
    if mode == "uids":
        uids = [u.encode() for u in args.uids]
    else:
        uids = search(conn, args)
    if not uids:
        return []

    found = []
    if mode == "folder":
        data = fetch(conn, uids, "BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)]")
        for uid in uids:
            if uid in data:
                found.append((uid, summarize(email.message_from_bytes(data[uid])), []))
    elif mode == "subject":
        needle = args.subject.lower()
        data = fetch(conn, uids, "BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)]")
        for uid in uids:
            if uid not in data:
                continue
            msg = email.message_from_bytes(data[uid])
            if needle in decode_str(msg.get("Subject")).lower():
                found.append((uid, summarize(msg), []))
    elif mode == "uids":
        data = fetch(conn, uids, "BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)]")
        for uid in uids:
            if uid in data:
                found.append((uid, summarize(email.message_from_bytes(data[uid])), []))
            else:
                print(f"  UID {uid.decode()} は見つかりませんでした（削除済みかもしれません）。")
    elif mode == "detect":
        print(f"  {len(uids)} 件を調べています...")
        data = fetch(conn, uids, "BODY.PEEK[]<0.24000>", batch=100)
        for uid in uids:
            if uid not in data:
                continue
            msg = email.message_from_bytes(data[uid])
            score, reasons = spam_score(msg)
            if args.trial:
                # 試験：試験中のルールや新しいルールのおかげで初めて候補に入るものだけを残す
                global TRIAL
                TRIAL = False
                base, _ = spam_score(msg)
                TRIAL = True
                if any("数字などで崩して" in r for r in reasons):
                    base -= 3
                if score >= args.threshold > base:
                    found.append((uid, summarize(msg), [f"{score}点"] + reasons))
                continue
            if score >= args.threshold:
                found.append((uid, summarize(msg), [f"{score}点"] + reasons))
    return found


def apply_action(conn, raw_folder, uids, move_to):
    typ, _ = conn.select(quote(raw_folder), readonly=False)
    if typ != "OK":
        print(f"  フォルダ「{imap_utf7_decode(raw_folder)}」を開けませんでした。")
        return 0
    done = 0
    for i in range(0, len(uids), 200):
        batch = b",".join(uids[i:i + 200]).decode()
        if move_to:
            typ, _ = conn.uid("COPY", batch, quote(move_to))
            if typ != "OK":
                print("  移動先へのコピーに失敗したため、このまとまりは削除しませんでした。")
                continue
        conn.uid("STORE", batch, "+FLAGS.SILENT", r"(\Deleted)")
        done += len(uids[i:i + 200])
    conn.expunge()
    return done


def clean_credential(text: str) -> str:
    """iPhone の自動変換で入りがちな文字を直す（“ ” → "、‘ ’ → '、前後の空白、全体を囲む引用符）。"""
    text = (text or "").strip()
    text = text.translate(str.maketrans({"“": '"', "”": '"', "„": '"', "‘": "'", "’": "'", "\u3000": " "}))
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1]
    return text.strip()


def connect(host, port, conn_factory=None):
    """IMAP サーバーに暗号化して接続する。つながらなければ古い暗号方式でもう一度試す。"""
    if conn_factory:
        return conn_factory(host, port)
    try:
        return imaplib.IMAP4_SSL(host, port, timeout=30)
    except ssl.SSLError as e:
        print(f"  通常の暗号化で接続できませんでした（{e}）。古い方式で再試行します。")
    except ConnectionResetError as e:
        print(f"  接続が切られました（{e}）。古い方式で再試行します。")
    ctx = ssl.create_default_context()
    ctx.minimum_version = ssl.TLSVersion.TLSv1
    ctx.maximum_version = ssl.TLSVersion.TLSv1_2
    ctx.set_ciphers("DEFAULT:@SECLEVEL=0")
    return imaplib.IMAP4_SSL(host, port, ssl_context=ctx, timeout=30)


def kept_previous(conn, args):
    """前回の候補のうち、今回の調査期間より前に届いていて、まだメールボックスに残っているもの。"""
    import json
    try:
        with open(args.keep_prev, encoding="utf-8") as f:
            prev = json.load(f)
    except (OSError, ValueError):
        return []
    if not isinstance(prev, dict) or prev.get("error"):
        return []
    cutoff = None
    if args.days:
        cutoff = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=args.days)
    old = {}
    for m in prev.get("items", []):
        try:
            when = datetime.datetime.fromisoformat(m.get("date") or "")
            if when.tzinfo is None:
                when = when.replace(tzinfo=datetime.timezone.utc)
        except ValueError:
            continue
        if cutoff is not None and when < cutoff and str(m.get("uid", "")).isdigit():
            old.setdefault(m.get("folder") or "INBOX", []).append(m)
    kept = []
    for folder, ms in old.items():
        typ, _ = conn.select(quote(imap_utf7_encode(folder)), readonly=True)
        if typ != "OK":
            continue
        typ, data = conn.uid("SEARCH", None, "UID", ",".join(m["uid"] for m in ms))
        alive = set(data[0].decode().split()) if typ == "OK" and data and data[0] else set()
        kept += [m for m in ms if m["uid"] in alive]
    print(f"  前回の候補から残したもの: {len(kept)} 件")
    return kept


def write_json(path, provider, results, error=None, detail=None, extra_items=()):
    """アプリが読む候補一覧を書き出す。"""
    import json
    items = []
    for raw, found in results.items():
        for uid, (date, frm, subj), reasons in found:
            score = 0
            if reasons and reasons[0].endswith("点"):
                score = int(reasons[0][:-1])
                reasons = reasons[1:]
            name, addr = email.utils.parseaddr(frm)
            try:
                ts = email.utils.parsedate_to_datetime(date).isoformat()
            except Exception:
                ts = ""
            items.append({"uid": uid.decode(), "folder": imap_utf7_decode(raw), "date": ts,
                          "name": name, "address": addr, "subject": subj,
                          "score": score, "reasons": reasons})
    seen = {(m["folder"], m["uid"]) for m in items}
    items += [m for m in extra_items if (m.get("folder"), m.get("uid")) not in seen]
    items.sort(key=lambda x: x["date"], reverse=True)
    data = {"provider": provider,
            "checked_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
            "items": items}
    if error:
        data["error"] = error
        data["error_detail"] = detail
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)


def parse_numbers(text: str, maximum: int):
    """「1,3,5-8」「all」などを番号のリストにする。"""
    text = unicodedata.normalize("NFKC", text).strip().lower()
    if not text:
        return []
    if text in ("all", "a", "全部", "すべて"):
        return list(range(1, maximum + 1))
    chosen = set()
    for piece in re.split(r"[,\s、]+", text):
        if not piece:
            continue
        m = re.fullmatch(r"(\d+)(?:[-~〜](\d+))?", piece)
        if not m:
            print(f"「{piece}」は番号として読めないので無視します。")
            continue
        a = int(m.group(1))
        b = int(m.group(2) or a)
        for n in range(min(a, b), max(a, b) + 1):
            if 1 <= n <= maximum:
                chosen.add(n)
    return sorted(chosen)


def main(argv=None, conn_factory=None):
    p = argparse.ArgumentParser(description="迷惑メールを探して、確認してから削除・移動します")
    p.add_argument("--provider", choices=sorted(PROVIDERS), default="biglobe",
                   help="メールサービス（既定: biglobe）")
    p.add_argument("--host", help="IMAP サーバー名を直接指定（--provider より優先）")
    p.add_argument("--user", default=os.environ.get("MAIL_USER"),
                   help="メールアドレス（環境変数 MAIL_USER でも可）")

    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--list-folders", action="store_true", help="フォルダ一覧を表示して終了")
    mode.add_argument("--subject", metavar="文字列",
                      help='件名にこの文字列を含むメールを対象にする（例: "[spam]"）')
    mode.add_argument("--uids", metavar="UID",
                      help="一覧に出た UID を指定して、そのメールだけを対象にする（例: 123,456）")
    mode.add_argument("--detect", action="store_true",
                      help="迷惑メールらしいメールを自動で探す")

    p.add_argument("--folder", action="append",
                   help="対象フォルダ（複数指定可）。省略時: --subject/--detect は受信箱、それ以外は迷惑メールフォルダ")
    p.add_argument("--all-folders", action="store_true",
                   help="ゴミ箱・送信済み・下書き・迷惑メール以外の全フォルダを対象にする")
    p.add_argument("--days", type=int, metavar="日数", help="直近この日数に届いたメールだけを対象にする（0 なら全期間）")
    p.add_argument("--older-than", type=int, metavar="日数", help="この日数より前に届いたメールだけを対象にする")
    p.add_argument("--trial", action="store_true", help="試験中のルールも点数に入れる（調整用）")
    p.add_argument("--threshold", type=int, default=4,
                   help="--detect で迷惑メールとみなす点数（既定 4。上げるほど慎重）")

    action = p.add_mutually_exclusive_group()
    action.add_argument("--delete", action="store_true", help="見つけたメールを削除する")
    action.add_argument("--move-to", metavar="フォルダ",
                        help='見つけたメールをこのフォルダへ移動する（"junk" で迷惑メールフォルダ）')
    p.add_argument("--yes", action="store_true", help="実行前の確認を省略する")
    p.add_argument("--pick", action="store_true",
                   help="一覧に番号を付け、削除・移動するメールを番号で選ぶ")
    p.add_argument("--json", metavar="ファイル",
                   help="見つかったメールの一覧を JSON で書き出す（アプリ用）")
    p.add_argument("--keep-prev", metavar="ファイル",
                   help="前回の候補一覧。今回調べた期間より古い候補のうち、まだ残っているメールを一覧に残す")
    p.add_argument("--show", type=int, default=50, help="一覧に表示する最大件数（既定 50）")
    args = p.parse_args(argv)
    global TRIAL
    TRIAL = args.trial

    if args.uids is not None:
        args.uids = [u for u in re.split(r"[,\s]+", args.uids.strip()) if u]
        if not args.uids or not all(u.isdigit() for u in args.uids):
            p.error("--uids には数字をカンマ区切りで指定してください")
        if args.folder and len(args.folder) > 1 or args.all_folders:
            p.error("--uids は 1 つのフォルダにしか使えません")
    if args.detect and args.days is None and args.older_than is None:
        args.days = 30  # 全件を本文まで調べると時間がかかるので既定は 30 日

    host, port, pw_hint = PROVIDERS[args.provider]
    host = args.host or host
    if args.pick and args.yes:
        p.error("--pick と --yes は一緒に使えません")
    try:
        user = args.user or input("ユーザー名（メールアドレス）: ").strip()
        password = os.environ.get("MAIL_PASSWORD") or getpass.getpass(f"パスワード（{pw_hint}）: ")
    except EOFError:
        print("\nユーザー名（MAIL_USER）とパスワード（MAIL_PASSWORD）が設定されていません。")
        return 1

    print(f"{host} に接続中...")
    def fail(code, detail):
        if args.json:
            write_json(args.json, args.provider, {}, error=code, detail=detail)
        return 1

    user, password = clean_credential(user), clean_credential(password)
    try:
        conn = connect(host, port, conn_factory)
    except (OSError, imaplib.IMAP4.error) as e:
        print(f"メールサーバー {host} につながりませんでした: {e!r}")
        print("サーバーが海外（GitHub など）からの接続を受け付けていない可能性があります。")
        return fail("connect_failed", f"{type(e).__name__}: {e}")
    try:
        try:
            conn.login(user, password)
        except imaplib.IMAP4.error as e:
            print(f"ログインに失敗しました: {e}")
            print(f"メールアドレスとパスワードを確認してください。パスワード: {pw_hint}")
            return fail("login_failed", str(e))
        except UnicodeEncodeError:
            print("ユーザー名かパスワードに、全角文字などメールサーバーに送れない文字が入っています。")
            return fail("bad_characters", "non-ASCII character in user name or password")

        folders = list_folders(conn)
        if args.list_folders:
            print("フォルダ一覧:")
            for flags, raw in folders:
                print(f"  {imap_utf7_decode(raw)}    [{flags}]")
            return 0

        mode_name = ("subject" if args.subject else "detect" if args.detect
                     else "uids" if args.uids else "folder")
        spam_folder = find_spam_folder(folders)

        if args.folder:
            targets = [imap_utf7_encode(f) for f in args.folder]
        elif args.all_folders:
            targets = normal_folders(folders)
        elif mode_name == "folder":
            if spam_folder is None:
                print("迷惑メールフォルダが見つかりませんでした。--list-folders で確認し、--folder で指定してください。")
                return 1
            targets = [spam_folder]
        else:
            targets = ["INBOX"]

        move_to = None
        if args.move_to:
            if args.move_to.lower() in ("junk", "spam", "迷惑メール"):
                move_to = spam_folder
                if move_to is None:
                    print("迷惑メールフォルダが見つかりませんでした。--move-to にフォルダ名を指定してください。")
                    return 1
            else:
                move_to = imap_utf7_encode(args.move_to)
            if move_to in targets:
                print("移動先と対象フォルダが同じです。")
                return 1

        results = {}
        total = 0
        for raw in targets:
            print(f"\nフォルダ「{imap_utf7_decode(raw)}」")
            found = scan_folder(conn, raw, mode_name, args)
            print(f"  該当: {len(found)} 件")
            if found:
                results[raw] = found
                total += len(found)

        if args.json:
            extra = kept_previous(conn, args) if args.keep_prev else []
            write_json(args.json, args.provider, results, extra_items=extra)

        if total == 0:
            print("\n対象のメールはありませんでした。")
            return 0

        print("\n" + "=" * 70)
        flat = [(raw, item) for raw, found in results.items() for item in found]
        limit = len(flat) if args.pick else args.show
        for no, (raw, (uid, (date, frm, subj), reasons)) in enumerate(flat[:limit], 1):
            print(f"{no:>3}. [{imap_utf7_decode(raw)}] UID {uid.decode()}  {date}")
            print(f"     差出人: {frm}")
            print(f"     件名  : {subj}")
            if reasons:
                print(f"     理由  : {' / '.join(reasons)}")
            print("-" * 70)
        if total > limit:
            print(f"（ほか {total - limit} 件は省略。--show で表示件数を増やせます）")
        print(f"合計 {total} 件")

        if not (args.delete or move_to):
            print("\n※ 確認のみです。削除は --delete（1通ずつ選ぶなら --pick も）、"
                  "迷惑メールフォルダへの移動は --move-to junk を付けて実行してください。")
            return 0

        verb = "完全に削除" if args.delete else f"「{imap_utf7_decode(move_to)}」へ移動"
        if args.pick:
            ans = input(f"\n{verb}する番号を入力してください（例: 1,3,5-8 / all = 全部 / 空欄 = 中止）: ")
            chosen = parse_numbers(ans, len(flat))
            if not chosen:
                print("中止しました。")
                return 0
            flat = [flat[i - 1] for i in chosen]
            print(f"{len(flat)} 件を選びました。")
            ans = input(f"選んだ {len(flat)} 件を{verb}します。よろしいですか？ [y/N]: ")
            if ans.strip().lower() not in ("y", "yes"):
                print("中止しました。")
                return 0
        elif not args.yes:
            ans = input(f"\n{total} 件を{verb}します。よろしいですか？ [y/N]: ")
            if ans.strip().lower() not in ("y", "yes"):
                print("中止しました。")
                return 0

        by_folder = {}
        for raw, (uid, _s, _r) in flat:
            by_folder.setdefault(raw, []).append(uid)
        done = 0
        for raw, uids in by_folder.items():
            done += apply_action(conn, raw, uids, move_to)
        print(f"{done} 件を{verb}しました。")
        return 0
    finally:
        try:
            conn.logout()
        except Exception:
            pass


if __name__ == "__main__":
    sys.exit(main())
