"""調整用：指定した UID のメールの件名・差出人・本文の先頭・リンク先を、見えない文字も含めて表示する。"""
import email, os, sys
import delete_spam as ds

host, port, _ = ds.PROVIDERS[os.environ["PROVIDER"]]
conn = ds.connect(host, port)
conn.login(ds.clean_credential(os.environ["MAIL_USER"]), ds.clean_credential(os.environ["MAIL_PASSWORD"]))
conn.select("INBOX", readonly=True)
uids = [u.strip().encode() for u in sys.argv[1].split(",") if u.strip()]
for uid, raw in ds.fetch(conn, uids, "BODY.PEEK[]<0.24000>").items():
    msg = email.message_from_bytes(raw)
    print("=" * 70, uid.decode() if isinstance(uid, bytes) else uid)
    for h in ("From", "Subject", "Reply-To", "Authentication-Results", "Received-SPF"):
        print(h, ":", ascii(ds.decode_str(msg.get(h)) if h in ("From", "Subject") else " | ".join(map(str, msg.get_all(h) or []))))
    text = ds.body_text(msg)
    print("BODY:", ascii(text[:1500]))
    print("HOSTS:", ds.link_hosts(text))
    print("SCORE:", ds.spam_score(msg))
conn.logout()
