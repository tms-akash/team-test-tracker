"""Upload an import file to the Team Test Tracker.

    python tracker_upload.py tracker-import.json          checks the file and shows a preview (saves nothing)
    python tracker_upload.py tracker-import.json --save   saves it

The person's upload key (from the tracker's Add data page) goes in the TRACKER_KEY
environment variable. It signs in as that person, so the tracker's database rules apply:
only active team members can save, and nothing can be deleted.
Uses only Python's standard library.
"""
import base64, datetime, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request

API_KEY = "AIzaSyC-KVjQotkJwL5Dko_943Xlvo3oIoaky_8"   # public web key of the tracker's Firebase project
PROJECT = "team-test-tracker"
DOCS = f"projects/{PROJECT}/databases/(default)/documents"
BASE = f"https://firestore.googleapis.com/v1/{DOCS}"

RES = ["Pass", "Fail", "Blocked", "N/A", "Not run"]
SEV = ["Critical", "Major", "Minor", "Low"]
PRI = ["High", "Medium", "Low"]
ST = ["New", "Open", "In progress", "Fixed", "Retest", "Closed", "Reopened"]
TYP = ["Positive", "Negative", "Edge"]
TYPES = {"coverage": "coverage", "tests": "test cases", "results": "test results", "bugs": "bugs", "bugupdate": "bug updates"}


class Stop(Exception):
    pass


# ---------- talking to the tracker ----------
def call(url, data=None, token=None, form=False):
    headers = {}
    if token:
        headers["Authorization"] = "Bearer " + token
    body = None
    if data is not None:
        body = urllib.parse.urlencode(data).encode() if form else json.dumps(data).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded" if form else "application/json"
    req = urllib.request.Request(url, data=body, headers=headers, method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read()).get("error", {})
            msg = msg.get("message") if isinstance(msg, dict) else str(msg)
        except Exception:
            msg = str(e)
        if e.code == 404:
            return None
        raise Stop(f"The tracker refused the request ({e.code}: {msg}).")
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise Stop(f"CANNOT_REACH_TRACKER: {e}. Use the import file and the tracker's Import box instead.")


def enc(v):
    if v is None: return {"nullValue": None}
    if isinstance(v, bool): return {"booleanValue": v}
    if isinstance(v, int): return {"integerValue": str(v)}
    if isinstance(v, float): return {"doubleValue": v}
    if isinstance(v, list): return {"arrayValue": {"values": [enc(x) for x in v]}}
    if isinstance(v, dict): return {"mapValue": {"fields": {k: enc(x) for k, x in v.items()}}}
    return {"stringValue": str(v)}


def dec(v):
    if "stringValue" in v: return v["stringValue"]
    if "booleanValue" in v: return v["booleanValue"]
    if "integerValue" in v: return int(v["integerValue"])
    if "doubleValue" in v: return v["doubleValue"]
    if "timestampValue" in v: return v["timestampValue"]
    if "arrayValue" in v: return [dec(x) for x in v["arrayValue"].get("values", [])]
    if "mapValue" in v: return {k: dec(x) for k, x in v["mapValue"].get("fields", {}).items()}
    return None


def sign_in(key):
    try:
        r = call(f"https://securetoken.googleapis.com/v1/token?key={API_KEY}", {"grant_type": "refresh_token", "refresh_token": key}, form=True)
    except Stop as e:
        if "CANNOT_REACH_TRACKER" in str(e): raise
        r = None
    if not r or "id_token" not in r:
        raise Stop("The upload key didn't work. Copy a fresh one from the tracker's Add data page.")
    part = r["id_token"].split(".")[1]
    email = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))).get("email", "").lower()
    return r["id_token"], email


def read_doc(token, col, id):
    r = call(f"{BASE}/{col}/{urllib.parse.quote(id, safe='')}", token=token)
    return {k: dec(v) for k, v in r.get("fields", {}).items()} if r else None


def read_all(token, col):
    out, page = [], ""
    while True:
        r = call(f"{BASE}/{col}?pageSize=300" + (f"&pageToken={urllib.parse.quote(page)}" if page else ""), token=token) or {}
        for d in r.get("documents", []):
            x = {k: dec(v) for k, v in d.get("fields", {}).items()}
            x["_id"] = d["name"].rsplit("/", 1)[1]
            x.setdefault("id", x["_id"])
            out.append(x)
        page = r.get("nextPageToken")
        if not page:
            return out


def commit(token, writes):
    for i in range(0, len(writes), 400):
        call(f"https://firestore.googleapis.com/v1/{DOCS}:commit", {"writes": writes[i:i + 400]}, token=token)


def merge_write(col, id, data):
    return {"update": {"name": f"{DOCS}/{col}/{id}", "fields": {k: enc(v) for k, v in data.items()}}, "updateMask": {"fieldPaths": list(data)}}


# ---------- the same checks as the tracker's Import box ----------
def today(): return datetime.date.today().isoformat()
def lc(v): return str(v or "").strip().lower()
def s(v): return v.strip() if isinstance(v, str) else ("" if v is None else str(v).strip())
def strs(v): return [x for x in (s(y) for y in (v if isinstance(v, list) else ([v] if v else []))) if x]
def slug(v): return re.sub(r"^-|-$", "", re.sub(r"[^a-z0-9]+", "-", str(v or "").lower()))
def clean_id(v): return re.sub(r"^-+|-+$", "", re.sub(r"[^A-Za-z0-9_.-]+", "-", s(v)))
def is_date(v): return bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", v))


def prepare(kind, items, S, me):
    ini, name, email = me["initials"], me["name"], me["email"]
    mine = lambda v: clean_id(v) if clean_id(v).upper().startswith(ini + "-") else ini + "-" + clean_id(v)
    stamp = lambda new: {"updatedBy": name, "updatedByEmail": email, "updatedOn": today(), **({"addedBy": name, "addedByEmail": email, "addedOn": today()} if new else {})}
    def find(arr, v):
        a, b = clean_id(v), mine(v)
        return next((x for x in arr if x["id"] == a or x["_id"] == a), None) or next((x for x in arr if x["id"] == b or x["_id"] == b), None)
    def next_id(k, taken):
        pre, n = f"{ini}-{k}-", 0
        for t in taken:
            m = re.fullmatch(re.escape(pre) + r"(\d+)", str(t), re.I)
            if m: n = max(n, int(m.group(1)))
        nid = pre + str(n + 1).zfill(3); taken.add(nid); return nid
    cov_keys = {slug(c.get("area")) + "--" + slug(c.get("screen")) for c in S["coverage"]}
    cov_adds, seen, rows = {}, set(), []
    taken_t, taken_b = {t["id"] for t in S["tests"]}, {b["id"] for b in S["bugs"]}
    def need_cov(area, screen):
        k = slug(area) + "--" + slug(screen)
        if k not in cov_keys and k not in cov_adds: cov_adds[k] = (area, screen)

    for n, it in enumerate(items, 1):
        errs = []
        if not isinstance(it, dict):
            rows.append({"n": n, "action": "error", "msg": "Not a valid item"}); continue
        if kind == "coverage":
            area, screen, pr = s(it.get("area")), s(it.get("screen")), s(it.get("priority"))
            if not area: errs.append("area missing")
            if not screen: errs.append("screen missing")
            if pr and pr not in PRI: errs.append(f'priority "{pr}" not allowed')
            if it.get("state") and s(it.get("state")) != "Not built yet": errs.append(f'state "{s(it.get("state"))}" not allowed')
            id = slug(area) + "--" + slug(screen)
            if id in seen: errs.append("same area and screen twice in this file")
            seen.add(id)
            if errs: rows.append({"n": n, "id": screen or "?", "action": "error", "msg": "; ".join(errs)}); continue
            ex = next((c for c in S["coverage"] if c["_id"] == id), None)
            data = {"area": area, "screen": screen}
            if pr: data["priority"] = pr
            if it.get("state"): data["state"] = "Not built yet"
            for k in ("notes", "planId", "reach"):
                if s(it.get(k)): data[k] = s(it.get(k))
            rows.append({"n": n, "id": id, "label": f"{area} › {screen}", "action": "update" if ex else "new", "col": "coverage", "data": {**data, **stamp(not ex)}})
        elif kind == "tests":
            title, area, screen, exp, st, r, ty, pr = (s(it.get("title")), s(it.get("area")), s(it.get("screen")), s(it.get("expected")),
                                                      strs(it.get("steps")), s(it.get("result")), s(it.get("type")), s(it.get("priority")))
            for k, v in (("title", title), ("area", area), ("screen", screen), ("expected", exp)):
                if not v: errs.append(k + " missing")
            if not st: errs.append("steps missing")
            if r and r not in RES: errs.append(f'result "{r}" not allowed')
            if ty and ty not in TYP: errs.append(f'type "{ty}" not allowed')
            if pr and pr not in PRI: errs.append(f'priority "{pr}" not allowed')
            if it.get("testedOn") and not is_date(s(it.get("testedOn"))): errs.append("testedOn must be YYYY-MM-DD")
            ex = next((t for t in S["tests"] if t["id"] == mine(it["id"])), None) if it.get("id") else None
            id = mine(it["id"]) if it.get("id") else ""
            if id and id in seen: errs.append("same ID twice in this file")
            if id: seen.add(id)
            if errs: rows.append({"n": n, "id": id or "(new)", "action": "error", "msg": "; ".join(errs)}); continue
            if not id: id = next_id("TC", taken_t)
            data = {"id": id, "title": title, "area": area, "screen": screen, "steps": st, "expected": exp}
            for k in ("preconditions", "notes", "build", "actual"):
                if s(it.get(k)): data[k] = s(it.get(k))
            if ty: data["type"] = ty
            if pr: data["priority"] = pr
            if r:
                data.update(result=r, testedBy=s(it.get("testedBy")) or name, testedOn=s(it.get("testedOn")) or today())
                if not s(it.get("testedBy")) or lc(it.get("testedBy")) == lc(name): data["testedByEmail"] = email
            elif not ex:
                data["result"] = "Not run"
            if strs(it.get("bugIds")): data["bugIds"] = strs(it.get("bugIds"))
            need_cov(area, screen)
            rows.append({"n": n, "id": id, "label": title, "action": "update" if ex else "new", "col": "tests", "data": {**data, **stamp(not ex)}})
        elif kind == "results":
            r = s(it.get("result")); ex = find(S["tests"], it["id"]) if it.get("id") else None
            if not it.get("id"): errs.append("id missing")
            elif not ex: errs.append(f"no test case {clean_id(it['id'])} or {mine(it['id'])} in the tracker")
            if r not in RES: errs.append(f'result "{r}" not allowed' if r else "result missing")
            if r in ("Fail", "Blocked") and not s(it.get("actual")): errs.append("actual is required for " + r)
            if it.get("testedOn") and not is_date(s(it.get("testedOn"))): errs.append("testedOn must be YYYY-MM-DD")
            if errs: rows.append({"n": n, "id": s(it.get("id")) or "?", "action": "error", "msg": "; ".join(errs)}); continue
            if ex["id"] in seen: rows.append({"n": n, "id": ex["id"], "action": "error", "msg": "same test case twice in this file"}); continue
            seen.add(ex["id"])
            data = {"result": r, "testedBy": s(it.get("testedBy")) or name, "testedOn": s(it.get("testedOn")) or today()}
            if not s(it.get("testedBy")) or lc(it.get("testedBy")) == lc(name): data["testedByEmail"] = email
            for k in ("actual", "build", "notes"):
                if s(it.get(k)): data[k] = s(it.get(k))
            if strs(it.get("bugIds")): data["bugIds"] = strs(it.get("bugIds"))
            rows.append({"n": n, "id": ex["id"], "label": f"{ex.get('title', '')} → {r}", "action": "update", "col": "tests", "data": {**data, **stamp(False)}})
        elif kind == "bugs":
            title, area, screen, sv, pr, stt, st = (s(it.get("title")), s(it.get("area")), s(it.get("screen")), s(it.get("severity")),
                                                    s(it.get("priority")), s(it.get("status")) or "New", strs(it.get("steps")))
            for k, v in (("title", title), ("area", area), ("screen", screen)):
                if not v: errs.append(k + " missing")
            if sv not in SEV: errs.append(f'severity "{sv}" not allowed' if sv else "severity missing")
            if pr not in PRI: errs.append(f'priority "{pr}" not allowed' if pr else "priority missing")
            if stt not in ST: errs.append(f'status "{stt}" not allowed')
            if not st: errs.append("steps missing")
            if not s(it.get("expected")): errs.append("expected missing")
            if not s(it.get("actual")): errs.append("actual missing")
            if it.get("reportedOn") and not is_date(s(it.get("reportedOn"))): errs.append("reportedOn must be YYYY-MM-DD")
            ex = next((b for b in S["bugs"] if b["id"] == mine(it["id"])), None) if it.get("id") else None
            id = mine(it["id"]) if it.get("id") else ""
            if id and id in seen: errs.append("same ID twice in this file")
            if id: seen.add(id)
            if errs: rows.append({"n": n, "id": id or "(new)", "action": "error", "msg": "; ".join(errs)}); continue
            if not id: id = next_id("BUG", taken_b)
            data = {"id": id, "title": title, "area": area, "screen": screen, "severity": sv, "priority": pr, "status": stt, "steps": st,
                    "expected": s(it.get("expected")), "actual": s(it.get("actual")),
                    "reportedBy": s(it.get("reportedBy")) or name, "reportedOn": s(it.get("reportedOn")) or today()}
            if not s(it.get("reportedBy")) or lc(it.get("reportedBy")) == lc(name): data["reportedByEmail"] = email
            for k in ("description", "preconditions", "build", "assignedTo"):
                if s(it.get(k)): data[k] = s(it.get(k))
            if strs(it.get("testIds")): data["testIds"] = strs(it.get("testIds"))
            if strs(it.get("shotFiles")): data["shotFiles"] = strs(it.get("shotFiles"))
            if stt == "Closed": data["closedOn"] = today()
            if not ex: data.update(comments=[], history=[])
            need_cov(area, screen)
            rows.append({"n": n, "id": id, "label": title, "action": "update" if ex else "new", "col": "bugs", "data": {**data, **stamp(not ex)}})
        elif kind == "bugupdate":
            ex = find(S["bugs"], it["id"]) if it.get("id") else None
            stt, sv, pr, asg, cm = (s(it.get(k)) for k in ("status", "severity", "priority", "assignedTo", "comment"))
            if not it.get("id"): errs.append("id missing")
            elif not ex: errs.append(f"no bug {clean_id(it['id'])} or {mine(it['id'])} in the tracker")
            if stt and stt not in ST: errs.append(f'status "{stt}" not allowed')
            if sv and sv not in SEV: errs.append(f'severity "{sv}" not allowed')
            if pr and pr not in PRI: errs.append(f'priority "{pr}" not allowed')
            if not errs and not (stt or sv or pr or asg or cm): errs.append("nothing to change")
            if errs: rows.append({"n": n, "id": s(it.get("id")) or "?", "action": "error", "msg": "; ".join(errs)}); continue
            if ex["id"] in seen: rows.append({"n": n, "id": ex["id"], "action": "error", "msg": "same bug twice in this file"}); continue
            seen.add(ex["id"])
            now = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
            data, his, changes = {}, list(ex.get("history") or []), []
            for k, label, v in (("status", "Status", stt), ("assignedTo", "Assigned to", asg), ("severity", "Severity", sv), ("priority", "Priority", pr)):
                if v and v != ex.get(k):
                    data[k] = v; changes.append(f"{label}: {ex.get(k) or 'none'} to {v}")
            if data.get("status") == "Fixed": data["fixedOn"] = today()
            if data.get("status") == "Closed": data["closedOn"] = today()
            if data.get("status") == "Reopened": data["closedOn"] = ""
            his += [{"by": name, "byEmail": email, "on": now, "change": c} for c in changes]
            if changes: data["history"] = his
            if cm: data["comments"] = list(ex.get("comments") or []) + [{"by": name, "byEmail": email, "on": now, "text": cm}]
            if not changes and not cm: rows.append({"n": n, "id": ex["id"], "action": "skip", "msg": "already up to date"}); continue
            rows.append({"n": n, "id": ex["id"], "label": "; ".join(changes + (["comment added"] if cm else [])), "action": "update", "col": "bugs", "data": {**data, **stamp(False)}})
    for k, (area, screen) in cov_adds.items():
        rows.append({"n": "-", "id": k, "label": f"{area} › {screen} (screen added to coverage)", "action": "new", "col": "coverage", "data": {"area": area, "screen": screen, **stamp(True)}})
    return rows


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    save = "--save" in sys.argv
    if len(args) != 1:
        raise Stop("Usage: python tracker_upload.py tracker-import.json [--save]   (upload key in TRACKER_KEY)")
    try:
        with open(args[0], encoding="utf-8") as f:
            j = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", f.read().strip()))
    except (OSError, ValueError) as e:
        raise Stop(f"Can't read the import file: {e}")
    kind, items = s(j.get("type")) if isinstance(j, dict) else "", j.get("items") if isinstance(j, dict) else None
    if kind not in TYPES or not isinstance(items, list):
        raise Stop(f'The file needs "type" (one of: {", ".join(TYPES)}) and an "items" list.')
    if not items: raise Stop("The file has no items.")
    if len(items) > 2000: raise Stop(f"That's {len(items)} items. Split the file into parts of 2,000 or fewer.")
    key = os.environ.get("TRACKER_KEY", "").strip()
    if not key: raise Stop("No upload key. Put it in the TRACKER_KEY environment variable (copy it from the tracker's Add data page).")

    token, email = sign_in(key)
    m = read_doc(token, "members", email)
    if not m or m.get("active") is not True:
        raise Stop(f"{email} isn't an active member of the tracker. Ask the admin.")
    me = {"email": email, "name": m.get("name") or email, "initials": str(m.get("initials") or "").upper()}
    S = {c: read_all(token, c) for c in ("coverage", "tests", "bugs")}
    rows = prepare(kind, items, S, me)
    ok = [r for r in rows if r["action"] in ("new", "update")]
    cnt = lambda a: sum(r["action"] == a for r in rows)

    print(f"Tracker preview for {me['name']} ({TYPES[kind]}): {cnt('new')} new, {cnt('update')} updated, {cnt('error')} with errors (not saved)" + (f", {cnt('skip')} unchanged" if cnt("skip") else ""))
    for r in rows[:300]:
        print(f"  {str(r['n']):>4}  {r['action'].upper():7} {r.get('id', ''):32} {r.get('label', '')}" + (f"  <- {r['msg']}" if r.get("msg") else ""))
    if len(rows) > 300: print(f"  ... and {len(rows) - 300} more rows")
    if not save:
        print("\nNothing saved yet. Run again with --save to save the new and updated rows." if ok else "\nNothing to save. Fix the errors and check again.")
        return
    if not ok:
        print("\nNothing to save."); return
    commit(token, [merge_write(r["col"], r["id"], r["data"]) for r in ok])
    n_new = sum(r["action"] == "new" for r in ok)
    log = {"on": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"), "by": me["name"], "byEmail": email,
           "action": f"Uploaded {TYPES[kind]} with Claude: {n_new} new, {len(ok) - n_new} updated", "items": [r["id"] for r in ok[:200]], "count": len(ok)}
    commit(token, [merge_write("log", f"{int(time.time() * 1000)}-{me['initials']}", log)])
    print(f"\nSaved to the tracker: {n_new} new, {len(ok) - n_new} updated.")


if __name__ == "__main__":
    try:
        main()
    except Stop as e:
        print(str(e), file=sys.stderr)
        sys.exit(1)
