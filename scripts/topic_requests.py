#!/usr/bin/env python3
"""
Themenwünsche der Zuschauer (Beyond the If): liest neue Kommentare auf YouTube + Instagram, erkennt Wünsche wie
"do one about sharks!" / "next quiz: Egypt" und sammelt sie in data/topic_requests.json (mit Stimmen & Namen).
Das Quiz nimmt regelmäßig den meistgewünschten Wunsch und sagt im Video "You asked for it!".
"""
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(HERE), str(ROOT / "anime")]
FILE = ROOT / "data" / "topic_requests.json"
SEEN = ROOT / "data" / "topic_requests_seen.json"
TASK = """These are viewer comments on a science quiz / what-if channel. Find comments that REQUEST a topic for a future
quiz or video (e.g. "do one about sharks", "next: ancient Egypt", "quiz on volcanoes please", "can you do the moon?").
Ignore everything else (praise, scores like 3/3, questions about the video). Topic must be a family-friendly
science/nature/history/space topic in 1–4 English words. No people's names, no politics, no violence.
Comments (JSON): {items}
Answer ONLY JSON: {{"requests": [{{"id": "...", "topic": "..."}}]}}"""


def _load(p, d):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return d


def norm(t):
    return re.sub(r"[^a-z0-9 ]", "", (t or "").lower()).strip()


STOP = {"a", "an", "the", "in", "of", "on", "about", "and", "for", "quiz", "please"}


def key(t):
    """Gleiches Thema = gleicher Schlüssel: "Whales" = "whale", "overrun in ice cream" = "Ice Cream Overrun"."""
    ws = []
    for w in norm(t).split():
        if w in STOP:
            continue
        if len(w) > 3 and w.endswith("ies"):
            w = w[:-3] + "y"
        elif len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        ws.append(w)
    return " ".join(sorted(set(ws))) or norm(t)


def merge(reqs):
    """Doppelte Einträge (Plural, andere Wortstellung) zusammenführen; Nutzer & Kommentar-Verweise vereinen."""
    out = {}
    for e in reqs.values():
        k = key(e["topic"])
        m = out.get(k)
        if not m:
            out[k] = {**e, "users": list(e.get("users", [])), "refs": list(e.get("refs", []))}
            continue
        for u in e.get("users", []):
            if u not in m["users"]:
                m["users"].append(u)
        for r in e.get("refs", []):
            if r["id"] not in {x["id"] for x in m["refs"]}:
                m["refs"].append(r)
        m["count"] = len(m["users"])
        m["used"] = m.get("used") or e.get("used", False)
        m["first"] = min(m.get("first", "9"), e.get("first", "9"))
    return out


def add_ref(e, user, src, cid):
    """Verweis auf den Wunsch-Kommentar merken (für Erwähnung + Antwort, wenn das Quiz online ist)."""
    e.setdefault("refs", [])
    if not any(r["user"] == user for r in e["refs"]):
        e["refs"].append({"user": user, "src": src, "id": cid})


def collect():
    reqs, seen = merge(_load(FILE, {})), set(_load(SEEN, []))
    items, every = [], []                             # every: auch schon gesehene Kommentare (für alte Wünsche)
    try:                                              # YouTube (1–2 Einheiten Kontingent)
        import upload
        yt = upload.service(os.environ["YT_REFRESH_TOKEN_WHATIF"])
        cid = yt.channels().list(part="id", mine=True).execute()["items"][0]["id"]
        for th in yt.commentThreads().list(part="snippet", allThreadsRelatedToChannelId=cid, maxResults=100,
                                           order="time", textFormat="plainText").execute().get("items", []):
            sn = th["snippet"]["topLevelComment"]["snippet"]
            every.append({"id": "yt:" + th["id"], "user": sn.get("authorDisplayName", "")})
            if th["id"] not in seen and sn.get("authorChannelId", {}).get("value") != cid:
                items.append({"id": "yt:" + th["id"], "user": sn.get("authorDisplayName", ""), "text": sn.get("textDisplay", "")[:300]})
    except Exception as e:  # noqa: BLE001
        print(f"  ⚠ Themenwünsche YouTube: {str(e)[:120]}")
    try:                                              # Instagram facts_mcwiebel
        import instagram
        if "whatif" in instagram.ACCOUNTS:
            tok = instagram.token_for("whatif")
            me = instagram.me(tok).get("username")
            for m in instagram._req("GET", "me/media", tok, fields="id", limit=15).get("data", []):
                for c in instagram._req("GET", f"{m['id']}/comments", tok, fields="id,text,username", limit=50).get("data", []):
                    every.append({"id": "ig:" + c["id"], "user": "@" + c.get("username", "")})
                    if "ig:" + c["id"] not in seen and c.get("username") != me:
                        items.append({"id": "ig:" + c["id"], "user": "@" + c.get("username", ""), "text": (c.get("text") or "")[:300]})
    except Exception as e:  # noqa: BLE001
        print(f"  ⚠ Themenwünsche Instagram: {str(e)[:120]}")
    if items:
        import gemini
        by_id = {x["id"]: x for x in items}
        for k in range(0, len(items), 40):
            try:
                js = gemini.ask_json(TASK.format(items=json.dumps([{"id": x["id"], "text": x["text"]} for x in items[k:k + 40]],
                                                                  ensure_ascii=False)), temperature=0.2)
            except Exception as e:  # noqa: BLE001
                print(f"  ⚠ Themenwünsche erkennen: {str(e)[:120]}")
                continue
            for r in (js.get("requests", []) if isinstance(js, dict) else js):
                src = by_id.get(str(r.get("id")))
                t = norm(r.get("topic"))
                if not src or not t or len(t) > 40:
                    continue
                e = reqs.setdefault(key(t), {"topic": r["topic"].strip(), "users": [], "count": 0, "used": False,
                                             "first": dt.date.today().isoformat(), "refs": []})
                if src["user"] not in e["users"]:
                    e["users"].append(src["user"])
                    e["count"] += 1
                add_ref(e, src["user"], src["id"][:2], src["id"][3:])
        seen |= set(by_id)
    for e in reqs.values():                           # ältere Wünsche ohne Verweis: Kommentar über den Namen finden
        for u in e["users"]:
            if not any(r["user"] == u for r in e.get("refs", [])):
                hit = next((c for c in every if c["user"] == u), None)
                if hit:
                    add_ref(e, u, hit["id"][:2], hit["id"][3:])
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(json.dumps(reqs, ensure_ascii=False, indent=1), encoding="utf-8")
    SEEN.write_text(json.dumps(sorted(seen)[-5000:]), encoding="utf-8")
    return reqs


def top_open(reqs):
    open_ = [e for e in reqs.values() if not e.get("used")]
    return max(open_, key=lambda e: (e["count"], e["first"] < "9"), default=None)


def mark_used(topic, video_id=None):
    reqs = merge(_load(FILE, {}))
    k = key(topic)
    if k in reqs:
        reqs[k]["used"] = True
        reqs[k]["used_on"] = dt.date.today().isoformat()
        if video_id:
            reqs[k]["video"] = video_id
        FILE.write_text(json.dumps(reqs, ensure_ascii=False, indent=1), encoding="utf-8")


def mention(e, platform):
    """Namen für Beschreibung/Caption: auf der eigenen Plattform als @-Verlinkung, sonst ohne @ (kein Fremd-Tag)."""
    src = {r["user"]: r["src"] for r in e.get("refs", [])}
    out = []
    for u in e.get("users", [])[:3]:
        name = u.lstrip("@")
        if src.get(u) == platform:
            out.append("@" + name)
        elif src.get(u):
            out.append(f"{name} ({'YouTube' if src[u] == 'yt' else 'Instagram'})")
        else:
            out.append(name)
    return " & ".join(out)


def thank_requesters(e, video_id, yt=None):
    """Antwortet unter den Wunsch-Kommentaren: "You asked for it – here's your quiz!" (benachrichtigt die Person)."""
    done = []
    for r in e.get("refs", []):
        if r.get("thanked"):
            continue
        try:
            if r["src"] == "yt" and yt is not None:
                yt.comments().insert(part="snippet", body={"snippet": {"parentId": r["id"], "textOriginal":
                    f"You asked for it! 🙌 Your {e['topic']} quiz is live: https://youtu.be/{video_id}"}}).execute()
            elif r["src"] == "ig":
                import instagram
                instagram._req("POST", f"{r['id']}/replies", instagram.token_for("whatif"),
                               message=f"You asked for it! 🙌 Your {e['topic']} quiz is out now on our YouTube "
                                       "(Beyond the If) and coming to our Reels soon!")
            else:
                continue
            r["thanked"] = True
            done.append(r["user"])
        except Exception as ex:  # noqa: BLE001
            print(f"  ⚠ Danke-Antwort an {r['user']}: {str(ex)[:120]}")
    return done


if __name__ == "__main__":
    r = collect()
    print(json.dumps(r, ensure_ascii=False, indent=1))
