# Mail

迷惑メールを IMAP で探して、確認してから削除・移動するスクリプトです。
Python 3.8 以上があれば、追加インストールなしで動きます。

## BIGLOBE：件名に [spam] が付いたメールを消す
```sh
python3 delete_spam.py --subject "[spam]"            # 確認だけ（受信箱）
python3 delete_spam.py --subject "[spam]" --delete   # 削除
python3 delete_spam.py --subject "[spam]" --all-folders --delete   # 全フォルダ対象
```

## iPhone の標準メールのアカウント：迷惑メールらしいものを探す
iPhone の「メール」アプリは、iCloud・Gmail などのアカウントを表示しているだけです。
そのアカウントのサーバーに直接つないで調べます。

```sh
python3 delete_spam.py --provider softbank --detect               # @i.softbank.jp の場合
python3 delete_spam.py --provider icloud --detect                 # 直近30日を調べて一覧表示
python3 delete_spam.py --provider icloud --detect --move-to junk  # 迷惑メールフォルダへ移動
python3 delete_spam.py --provider icloud --detect --delete        # 削除
python3 delete_spam.py --provider icloud --detect --days 90       # 直近90日を調べる
```

`--provider` は `biglobe`（既定）/ `softbank`（@i.softbank.jp）/ `icloud` / `gmail` / `yahoo`。それ以外は `--host` でサーバー名を指定します。

| サービス | パスワード |
|---|---|
| BIGLOBE | メールパスワード |
| SoftBank (@i.softbank.jp) | My SoftBank で確認・設定したパスワード（ユーザー名も My SoftBank で確認） |
| iCloud | App 用パスワード（account.apple.com →「サインインとセキュリティ」→「App 用パスワード」で作成） |
| Gmail | アプリ パスワード（2 段階認証を有効にして作成） |
| Yahoo! メール | パスワード（メール設定で IMAP を有効にしておく） |

### 判定のしかた（--detect）
次の点を足し合わせて、4 点以上（`--threshold` で変更可）を迷惑メール候補にします。理由も一緒に表示します。

- 送信元の認証失敗（SPF / DKIM / DMARC）
- Amazon・楽天・三井住友・ゆうちょ・佐川急便などを名乗っているのに、送信元が本物のドメインではない
- 「アカウント停止」「本人確認」「24時間以内」などのあおり文句
- IP アドレス直のリンク、短縮 URL、怪しいドメイン（.top / .xyz / .cn など）
- 「Ａｍａｚ０ｎ」のように、ブランド名を全角や数字で崩して書いている
- 表示名のアドレスと実際の送信元が違う、返信先が別ドメイン

自動判定なので、間違いもあり得ます。最初は一覧だけ見て、問題なければ `--move-to junk`（あとで戻せる）を使うのがおすすめです。

## その他
```sh
python3 delete_spam.py --list-folders   # フォルダ一覧
python3 delete_spam.py                  # 迷惑メールフォルダの中身を確認
python3 delete_spam.py --delete         # 迷惑メールフォルダを空にする
```

- `--delete` / `--move-to` を付けない限り、何も変更しません。実行前にも確認があります。
- 削除したメールは元に戻せません。
- パスワードは実行時に入力します（画面に表示されず、保存もしません）。
