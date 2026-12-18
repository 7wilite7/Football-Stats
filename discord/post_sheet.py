"""Post new football stat-sheet PDFs to the HitRateHub Discord, tagging @everyone.

The daily sheets are built in the "Football Quick Asks" Claude chat and committed to sheets/football/.
Each push that adds a PDF there runs this script, which posts every new PDF once.
A PDF can have a sidecar .txt with the same name holding the message; otherwise
"@everyone **FOOTBALL STAT SHEETS**" is used.
Posted files are listed in sheets/football/posted.txt so nothing is posted twice.
Needs the DISCORD_WEBHOOK_FOOTBALL_STATSHEETS secret; without it, prints what it would post.
Usage: python discord/post_sheet.py [--latest]   (--latest reposts the newest PDF)
"""
import glob, json, os, sys, urllib.request, uuid

DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sheets", "football")
SENT = os.path.join(DIR, "posted.txt")
IDS = os.path.join(DIR, "message_ids.tsv")  # name<TAB>Discord message id, so a post can be deleted
DEFAULT = "@everyone **FOOTBALL STAT SHEETS**"


def post(hook, path, text):
    b = uuid.uuid4().hex
    payload = json.dumps({"content": text, "allowed_mentions": {"parse": ["everyone"]}})
    body = (f"--{b}\r\nContent-Disposition: form-data; name=\"payload_json\"\r\nContent-Type: application/json\r\n\r\n{payload}\r\n"
            f"--{b}\r\nContent-Disposition: form-data; name=\"files[0]\"; filename=\"{os.path.basename(path)}\"\r\n"
            f"Content-Type: application/pdf\r\n\r\n").encode() + open(path, "rb").read() + f"\r\n--{b}--\r\n".encode()
    req = urllib.request.Request(hook + "?wait=true", data=body, headers={"Content-Type": f"multipart/form-data; boundary={b}", "User-Agent": "HitRateHub"})
    return json.loads(urllib.request.urlopen(req, timeout=30).read() or b"{}").get("id", "")


def delete(hook, mid):
    req = urllib.request.Request(f"{hook}/messages/{mid}", method="DELETE", headers={"User-Agent": "HitRateHub"})
    urllib.request.urlopen(req, timeout=30).read()


def remove(hook):
    """Delete the Discord posts for PDFs listed in sheets/football/delete.txt, then clear that list."""
    path = os.path.join(DIR, "delete.txt")
    names = [n.strip() for n in open(path).read().splitlines() if n.strip()] if os.path.exists(path) else []
    if not names or not hook:
        return
    rows = [l.split("\t") for l in open(IDS).read().splitlines()] if os.path.exists(IDS) else []
    for name, mid in [r for r in rows if len(r) == 2 and r[0] in names]:
        try:
            delete(hook, mid); print("Deleted post for", name)
        except Exception as e:
            print("Could not delete", name, e)
    open(path, "w").close()


def main():
    pdfs = sorted(glob.glob(os.path.join(DIR, "*.pdf")), key=os.path.getmtime)
    sent = open(SENT).read().splitlines() if os.path.exists(SENT) else []
    todo = pdfs[-1:] if "--latest" in sys.argv else [p for p in pdfs if os.path.basename(p) not in sent]
    hook = os.environ.get("DISCORD_WEBHOOK_FOOTBALL_STATSHEETS")
    remove(hook)
    for p in todo:
        side = p[:-4] + ".txt"
        text = open(side).read().strip() if os.path.exists(side) else DEFAULT
        if not hook:
            print("DISCORD_WEBHOOK_FOOTBALL_STATSHEETS not set; would post", os.path.basename(p), "with:", text); continue
        mid = post(hook, p, text)
        print("Posted", os.path.basename(p), mid)
        if os.path.basename(p) not in sent:
            with open(SENT, "a") as f:
                f.write(os.path.basename(p) + "\n")
        with open(IDS, "a") as f:
            f.write(f"{os.path.basename(p)}\t{mid}\n")


if __name__ == "__main__":
    main()
