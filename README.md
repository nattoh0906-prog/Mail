# Mail

BIGLOBE メールの迷惑メールを IMAP で確認・削除するスクリプトです。

## 必要なもの
- Python 3.8 以上（追加インストール不要）
- BIGLOBE のメールアドレスとメールパスワード

## 使い方
```sh
# 1. フォルダ一覧を確認
python3 delete_spam.py --list-folders

# 2. 迷惑メールを一覧表示（まだ削除しない）
python3 delete_spam.py

# 3. 確認してから削除
python3 delete_spam.py --delete

# 7日より前に届いた迷惑メールだけ削除
python3 delete_spam.py --delete --older-than 7

# フォルダ名を自分で指定
python3 delete_spam.py --folder "迷惑メール" --delete
```

- 迷惑メールフォルダは自動で探します。見つからないときは `--list-folders` で名前を確認して `--folder` で指定してください。
- `--delete` を付けない限り、何も削除しません。
- 削除したメールは元に戻せません。
- パスワードは実行時に入力します（画面には表示されません）。ファイルには保存しません。
