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
DEFAULT = "@everyone **FOOTBALL STAT SHEETS**"


def post(hook, path, text):
    b = uuid.uuid4().hex
    payload = json.dumps({"content": text, "allowed_mentions": {"parse": ["everyone"]}})
    body = (f"--{b}\r\nContent-Disposition: form-data; name=\"payload_json\"\r\nContent-Type: application/json\r\n\r\n{payload}\r\n"
            f"--{b}\r\nContent-Disposition: form-data; name=\"files[0]\"; filename=\"{os.path.basename(path)}\"\r\n"
            f"Content-Type: application/pdf\r\n\r\n").encode() + open(path, "rb").read() + f"\r\n--{b}--\r\n".encode()
    req = urllib.request.Request(hook, data=body, headers={"Content-Type": f"multipart/form-data; boundary={b}", "User-Agent": "HitRateHub"})
    urllib.request.urlopen(req, timeout=30).read()


def main():
    pdfs = sorted(glob.glob(os.path.join(DIR, "*.pdf")), key=os.path.getmtime)
    sent = open(SENT).read().splitlines() if os.path.exists(SENT) else []
    todo = pdfs[-1:] if "--latest" in sys.argv else [p for p in pdfs if os.path.basename(p) not in sent]
    if not todo:
        print("Nothing new to post"); return
    hook = os.environ.get("DISCORD_WEBHOOK_FOOTBALL_STATSHEETS")
    for p in todo:
        side = p[:-4] + ".txt"
        text = open(side).read().strip() if os.path.exists(side) else DEFAULT
        if not hook:
            print("DISCORD_WEBHOOK_FOOTBALL_STATSHEETS not set; would post", os.path.basename(p), "with:", text); continue
        post(hook, p, text)
        print("Posted", os.path.basename(p))
        if os.path.basename(p) not in sent:
            with open(SENT, "a") as f:
                f.write(os.path.basename(p) + "\n")


if __name__ == "__main__":
    main()
