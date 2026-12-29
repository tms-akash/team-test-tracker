# -*- coding: utf-8 -*-
"""Team Test Tracker - Publish (admins only).

Double-click Publish.bat (in the folder above), or run:
    python publish.py            get the latest plan, read Zoho, lock, upload
    python publish.py get        only download and unlock the shared coverage plan
    python publish.py --local    build and lock, but do NOT upload (for checking)
    python publish.py new-password   publish once with a NEW team password (asks for the old one first)

What it does, in order:
  1. Downloads the latest version of the tracker (git pull).
  2. Brings the ONE shared coverage plan up to date (never overwrites the other admin's change).
  3. Reads every bug ticket from Zoho through the admin's own zoho.py (the key stays on this laptop).
  4. Builds the page data, locks it with the team password, and uploads it (git push).

The team password is typed in when asked (or given in the TRACKER_PASSWORD environment variable).
It is never saved in any file. Nothing secret goes into the repository: only locked files.
"""

import base64
import datetime
import getpass
import hashlib
import html
import json
import os
import re
import subprocess
import sys
import tempfile
from html.parser import HTMLParser

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA = os.path.join(ROOT, "data")
SETTINGS = os.path.join(HERE, "settings.local.json")
STATE = os.path.join(HERE, ".state.json")
WORK = os.path.join(HERE, "work")

LOCK_TRACKER = os.path.join(DATA, "tracker.lock")
LOCK_PLAN = os.path.join(DATA, "plan.lock")
PLAN_VERSION = os.path.join(DATA, "plan.version")

BUG_TAG_ID = "875514000005992225"      # the "Bug" tag in the Zoho project "Bottlecapps POS system"
ITERATIONS = 600000                    # password stretching; the page uses the same number
SITE = "https://tms-akash.github.io/team-test-tracker/"


def stop(msg):
    print("\nSTOPPED: " + msg)
    sys.exit(1)


def say(msg):
    print(msg, flush=True)


# ------------------------------------------------------------------ settings
def settings():
    s = {"plan_path": os.path.join(WORK, "coverage-plan.md"),
         "zoho_path": os.path.join(HERE, "zoho.py")}
    if os.path.exists(SETTINGS):
        with open(SETTINGS, encoding="utf-8") as f:
            s.update(json.load(f))
    return s


def state():
    if os.path.exists(STATE):
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_state(st):
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1)


# ------------------------------------------------------------------ locking
def _aes():
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        return AESGCM
    except ImportError:
        stop('the "cryptography" package is missing. Run once:  python -m pip install cryptography')


def lock(text, password):
    AESGCM = _aes()
    salt, iv = os.urandom(16), os.urandom(12)
    key = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, ITERATIONS, 32)
    ct = AESGCM(key).encrypt(iv, text.encode("utf-8"), None)
    b = lambda x: base64.b64encode(x).decode("ascii")
    return json.dumps({"v": 1, "kdf": "PBKDF2-SHA256", "iter": ITERATIONS,
                       "salt": b(salt), "iv": b(iv), "ct": b(ct)})


def unlock(blob, password):
    AESGCM = _aes()
    d = json.loads(blob)
    u = lambda k: base64.b64decode(d[k])
    key = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), u("salt"), d["iter"], 32)
    try:
        return AESGCM(key).decrypt(u("iv"), u("ct"), None).decode("utf-8")
    except Exception:
        return None


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def password():
    pw = os.environ.get("TRACKER_PASSWORD")
    if not pw:
        pw = getpass.getpass("Team password: ")
    if len(pw) < 12:
        stop("the team password must be at least 12 characters (a phrase of 4-5 words is best).")
    return pw


def check_password(pw):
    """Run AFTER getting the latest version, so an old password can never be used after a change."""
    if os.path.exists(LOCK_PLAN) and unlock(read(LOCK_PLAN), pw) is None:
        stop("wrong team password (it does not open the tracker's current data).")


# ------------------------------------------------------------------ git
def git(*args, check=True):
    r = subprocess.run(["git"] + list(args), cwd=ROOT, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if check and r.returncode != 0:
        stop("git %s failed:\n%s" % (" ".join(args), (r.stderr or r.stdout).strip()))
    return r


def pull():
    say("1. Getting the latest version of the tracker ...")
    if os.path.isdir(DATA):
        git("checkout", "--", "data", check=False)   # data is rebuilt every time; drop old local builds
    git("pull", "--ff-only", "--quiet")


# ------------------------------------------------------------------ the one shared plan
def sync_plan(s, pw, only_get=False):
    """Make the local plan and the shared (locked) plan agree, without losing anyone's change."""
    say("2. Checking the shared coverage plan ...")
    path = s["plan_path"]
    st = state()
    base = st.get("plan_base")                          # version this laptop last got or published
    remote = read(PLAN_VERSION).strip() if os.path.exists(PLAN_VERSION) else None
    local = sha(read(path)) if os.path.exists(path) else None

    def take_remote(why):
        text = unlock(read(LOCK_PLAN), pw)
        if text is None:
            stop("wrong team password.")
        if os.path.exists(path) and sha(read(path)) not in (remote, base):
            keep = os.path.join(WORK, "plan-before-get-%s.md" % datetime.datetime.now().strftime("%Y%m%d-%H%M%S"))
            write(keep, read(path))
            say("   Your old copy was kept as " + keep)
        write(path, text)
        st["plan_base"] = remote
        save_state(st)
        say("   " + why)
        return text

    if remote is None:
        if local is None:
            stop("no coverage plan yet. Put the plan at: " + path)
        say("   First publish: your plan becomes the shared plan.")
        return read(path)
    if only_get:
        return take_remote("Got the latest shared plan.")
    if local is None:
        return take_remote("Got the shared plan (you had none).")
    if local == remote:
        st["plan_base"] = remote
        save_state(st)
        say("   Plan is the same as the shared one.")
        return read(path)
    if remote == base:
        say("   You changed the plan; your version will be shared.")
        return read(path)
    if local == base:
        return take_remote("The other admin changed the plan; you now have their latest version.")
    stop("BOTH admins changed the coverage plan since your last publish.\n"
         "   Nothing was uploaded. Agree with the other admin which changes to keep, then either:\n"
         "   - run 'Publish.bat get' to take their version (yours is kept as a backup copy), or\n"
         "   - ask them to take yours.")


# ------------------------------------------------------------------ coverage plan -> data
REF = re.compile(r"TS_[A-Z]+-\d+|\bC\d{3}\b|observation \d+|\bobs \d+|RBAC #|\bBUG-\d+", re.I)


def clean_note(t):
    """Drop internal references (scenario IDs, candidate numbers) from a note."""
    t = re.sub(r"\s*\([^()]*\)", lambda m: "" if REF.search(m.group(0)) else m.group(0), t)
    parts = [p for p in re.split(r";\s*", t) if not REF.search(p)]
    t = "; ".join(parts).strip(" ;,")
    return no_names(t)


def no_names(t):
    """The team page names nobody: the person who decided something is shown as Admin."""
    return re.sub(r"\b(?:the )?tester(?:'s)?\b", "Admin", t, flags=re.I)


def md_inline(t):
    t = html.escape(t, quote=False)
    t = re.sub(r"`([^`]+)`", r"<code>\1</code>", t)
    t = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", t)
    t = re.sub(r"&lt;a id=&quot;[^&]*&quot;(?: name=&quot;[^&]*&quot;)?&gt;&lt;/a&gt;", "", t)
    t = re.sub(r'&lt;a id="[^"]*"(?: name="[^"]*")?&gt;&lt;/a&gt;', "", t)
    return t


def cells(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def parse_plan(md):
    lines = md.splitlines()
    plan = {"version": "", "families": [], "depths": []}
    m = re.search(r"\*\*Version:\*\*\s*([^·]+)", md)
    plan["version"] = m.group(1).strip() if m else ""
    # the five depths table (section 2)
    in2 = False
    for l in lines:
        if l.startswith("## 2."):
            in2 = True
            continue
        if in2 and l.startswith("## "):
            break
        if in2 and re.match(r"\| \*\*L\d\*\*", l):
            c = cells(l)
            plan["depths"].append({"level": c[0].strip("*"), "plain": c[1], "done": md_inline(c[2])})
    # families
    heads = [i for i, l in enumerate(lines) if re.match(r'^### <a id="detail-\d+"', l)]
    for k, i in enumerate(heads):
        stop_at = heads[k + 1] if k + 1 < len(heads) else len(lines)
        n = int(re.search(r"detail-(\d+)", lines[i]).group(1))
        name = re.sub(r"^### <a[^>]*></a>\s*", "", lines[i]).strip()
        name = re.sub(r"^Family \d+\s*", "", name)
        fam = {"n": n, "name": name, "risk": "", "why": "", "rows": []}
        for l in lines[i + 1:stop_at]:
            if l.startswith("## "):
                break
            if l.startswith("**Risk:"):
                fam["risk"] = l.replace("**Risk:", "").replace("**", "").strip()
            elif l.startswith("Why "):
                fam["why"] = no_names(md_inline(l.strip()))
            elif re.match(r"\| CM-\d\d-\d\d \|", l):
                c = cells(l) + [""] * 9
                fam["rows"].append({"id": c[0], "what": c[1], "nb": c[2], "nr": c[3],
                                    "b": c[4], "r": c[5], "note": clean_note(c[6])})
        plan["families"].append(fam)
    if not plan["families"]:
        stop("the coverage plan has no families - is it the right file?")
    return plan


# ------------------------------------------------------------------ Zoho -> bugs
KEEP = {"p", "b", "strong", "i", "em", "ul", "ol", "li", "br", "div", "u"}


class Clean(HTMLParser):
    """Keep only simple formatting tags, no attributes, no links or scripts."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        elif tag in KEEP and not self.skip:
            self.out.append("<%s>" % ("p" if tag == "div" else tag))

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
        elif tag in KEEP and tag != "br" and not self.skip:
            self.out.append("</%s>" % ("p" if tag == "div" else tag))

    def handle_data(self, data):
        if not self.skip:
            self.out.append(html.escape(data, quote=False))


def clean_html(h):
    c = Clean()
    c.feed(h or "")
    out = "".join(c.out)
    out = re.sub(r"<p>\s*</p>", "", out)
    return out


def text_of(h):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", h or ""))).strip()


SEV = {"critical": "Critical", "major": "Major", "minor": "Minor", "low": "Low", "cosmetic": "Low"}
PRI = {"high": "High", "medium": "Medium", "low": "Low"}


def field(text, names):
    for n in names:
        m = re.search(n + r"\s*:\s*([^·|\n]+?)(?:\s+(?:·|Priority:|Status:|Severity|Steps|Pre-conditions|Found|QA reference|Screen)|$)", text)
        if m:
            return m.group(1).strip(" .;")
    return ""


def parse_bug(t):
    desc = t.get("description") or ""
    txt = text_of(desc)
    sev_raw = field(txt, [r"Severity / type", r"Severity"])
    sev = SEV.get(sev_raw.split("/")[0].strip().lower(), "Not set") if sev_raw else "Not set"
    pri_raw = field(txt, [r"Priority"])
    pri = PRI.get(pri_raw.split()[0].lower(), "Not set") if pri_raw else "Not set"
    mod = field(txt, [r"Module", r"Area"])
    mod = re.sub(r"^P\d+\s*-\s*", "", mod)
    top = re.split(r"\s*[›>]\s*|\s*:\s*", mod)[0].strip() if mod else ""
    if top.lower() == "portal" and ":" in mod:
        top = mod.split(":", 1)[1].split("›")[0].strip()
    title = re.sub(r"^Bug\s*-\s*", "", t.get("name") or "").strip()
    d = lambda s: "%s-%s-%s" % (s[6:10], s[0:2], s[3:5]) if s and len(s) >= 10 else ""
    return {"key": t.get("key"), "title": title, "status": (t.get("status") or {}).get("name", ""),
            "sev": sev, "pri": pri, "module": top or "Not set", "module_full": mod,
            "created": d(t.get("created_time", "")), "updated": d(t.get("last_updated_time", "")),
            "url": ((t.get("link") or {}).get("web") or {}).get("url", ""),
            "desc": clean_html(desc)}


def read_bugs(s):
    say("3. Reading the bugs from Zoho ...")
    zp = s["zoho_path"]
    if not os.path.exists(zp):
        stop("zoho.py not found at " + zp + "  (see the admin guide)")
    fd, tmp = tempfile.mkstemp(suffix=".json")
    os.close(fd)
    try:
        r = subprocess.run([sys.executable, zp, "tasks-all", tmp], capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        if r.returncode != 0:
            stop("reading Zoho failed:\n" + (r.stdout + r.stderr).strip()[-800:])
        with open(tmp, encoding="utf-8") as f:
            tasks = json.load(f)
    finally:
        os.remove(tmp)
    bugs = [parse_bug(t) for t in tasks
            if any(str(g.get("id")) == BUG_TAG_ID for g in (t.get("tags") or []))]
    bugs.sort(key=lambda b: int(re.sub(r"\D", "", b["key"] or "0") or 0), reverse=True)
    say("   %d tickets read, %d of them bugs." % (len(tasks), len(bugs)))
    return bugs


# ------------------------------------------------------------------ main
def main():
    args = sys.argv[1:]
    only_get = "get" in args
    local_only = "--local" in args
    s = settings()
    pw = password()
    new_pw = None
    if "new-password" in args:
        new_pw = os.environ.get("TRACKER_NEW_PASSWORD") or getpass.getpass("NEW team password: ")
        if not os.environ.get("TRACKER_NEW_PASSWORD") and getpass.getpass("NEW team password again: ") != new_pw:
            stop("the two new passwords are not the same.")
        if len(new_pw) < 12:
            stop("the new team password must be at least 12 characters.")
    pull()
    check_password(pw)
    plan_md = sync_plan(s, pw, only_get)
    if only_get:
        say("\nDone. The shared plan is at: " + s["plan_path"])
        return
    plan = parse_plan(plan_md)
    bugs = read_bugs(s)

    say("4. Building and locking ...")
    if new_pw:
        pw = new_pw
        if os.path.exists(PLAN_VERSION):
            os.remove(PLAN_VERSION)                     # forces the shared plan to be locked again
    now = datetime.datetime.now()
    data = {"updated": now.strftime("%Y-%m-%dT%H:%M"), "by": "Admin", "plan": plan, "bugs": bugs}
    write(LOCK_TRACKER, lock(json.dumps(data, ensure_ascii=False, separators=(",", ":")), pw))
    ver = sha(plan_md)
    if not (os.path.exists(PLAN_VERSION) and read(PLAN_VERSION).strip() == ver
            and unlock(read(LOCK_PLAN), pw) is not None):
        write(LOCK_PLAN, lock(plan_md, pw))
        write(PLAN_VERSION, ver + "\n")
    rows = sum(len(f["rows"]) for f in plan["families"])

    if local_only:
        say("\nBuilt locally, NOT uploaded: %d bugs, %d rows." % (len(bugs), rows))
        return
    say("5. Uploading ...")
    git("add", "data")
    if git("diff", "--cached", "--quiet", check=False).returncode == 0:
        say("   Nothing new to upload.")
    else:
        git("commit", "--quiet", "-m", "Publish %s" % now.strftime("%Y-%m-%d %H:%M"))
        r = git("push", "--quiet", check=False)
        if r.returncode != 0:
            git("reset", "--soft", "HEAD~1", check=False)
            why = (r.stderr or r.stdout).strip()
            if "rejected" in why or "fetch first" in why:
                stop("upload refused - the other admin published a moment ago. Run Publish again.")
            stop("upload failed. Nothing was published. GitHub said:\n" + why[-600:])
    st = state()
    st["plan_base"] = ver
    save_state(st)
    say("\nPublished: %d bugs, %d rows.\nLink: %s" % (len(bugs), rows, SITE))


if __name__ == "__main__":
    main()
