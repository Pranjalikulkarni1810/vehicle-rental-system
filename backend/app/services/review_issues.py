"""Reviews that raise service requests (aspect-based sentiment analysis).

A star rating says a car is bad; the comment says WHY ("AC not cooling", "brakes squeak"). We split each
comment into clauses, find which car PART a clause talks about (a small lexicon), and score that clause
with VADER sentiment plus a list of problem words. Complaints are stored with the comment in MongoDB.
When the same part of the same car gets COMPLAINTS_TO_OPEN complaints since its last service, a
Service_Request opens in MySQL (one open request per car and part: uq_request_one_open). Logging a service
for the car (sp_log_service) closes them.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any

from app.db import mongo, mysql
from app.services import audit
from app.services.ratings import sentiment

COMPLAINTS_TO_OPEN = 2
LOOKBACK_DAYS = 90

# part -> words that mean the clause is about that part (lower case, matched on word boundaries)
PARTS: dict[str, list[str]] = {
    "AC": ["ac", "a/c", "a.c", "air con", "aircon", "air conditioning", "air conditioner", "cooling", "blower",
           "climate control"],
    "Brakes": ["brake", "brakes", "braking", "abs"],
    "Tyres": ["tyre", "tyres", "tire", "tires", "puncture", "punctured", "flat tyre", "wheel", "wheels"],
    "Engine": ["engine", "pickup", "acceleration", "accelerate", "stalled", "stalling", "overheat", "overheating",
               "gear", "gears", "gearbox", "clutch", "starting", "won't start", "wont start", "exhaust"],
    "Electrical": ["battery", "headlight", "headlights", "lights", "indicator", "horn", "wiper", "wipers",
                   "music system", "stereo", "charger", "charging port", "dashboard"],
    "Interior": ["seat", "seats", "seatbelt", "seat belt", "interior", "smell", "smelly", "dirty", "stain",
                 "stains", "clean", "cleanliness", "upholstery", "mat", "mats", "window", "windows", "door"],
    "Steering": ["steering", "suspension", "alignment", "vibration", "vibrates", "pulls", "shock absorber",
                 "bumpy"],
}
# words that mark a clause as a complaint even when VADER finds it neutral ("AC not cooling")
PROBLEM = re.compile(
    r"\b(not\s+\w+ing|not working|doesn'?t work|didn'?t work|broken|faulty|noisy|noise|squeak\w*|weak|issue|"
    r"problem|leak\w*|smell\w*|dirty|torn|stain\w*|flat|puncture\w*|stuck|dead|vibrat\w*|overheat\w*|worn|"
    r"loose|hard|jerk\w*|rattl\w*|poor|bad|failed|fail\w*|low|slipping|grind\w*|hot|pulls|pulling)\b")
NO_PROBLEM = re.compile(r"\b(no (issue|issues|problem|problems|complaints?)|not bad|without (any )?(issue|problem))\b")
CLAUSE_SPLIT = re.compile(r"[.!?;\n]+|,|\bbut\b|\bhowever\b|\balthough\b|\band the\b", re.I)

_PATTERNS = {part: re.compile(r"(?<![\w/])(" + "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True))
                              + r")(?![\w/])") for part, words in PARTS.items()}


def analyse(text: str) -> list[dict[str, Any]]:
    """Every part a comment mentions, with the clause, its sentiment and whether it is a complaint."""
    found: dict[str, dict[str, Any]] = {}
    for clause in (c.strip() for c in CLAUSE_SPLIT.split(text or "")):
        if not clause:
            continue
        low = clause.lower()
        for part, pat in _PATTERNS.items():
            m = pat.search(low)
            if not m:
                continue
            score = sentiment(clause)["compound"]
            fine = bool(NO_PROBLEM.search(low))
            if fine:
                score = max(score, 0.3)    # "no issues with the engine" is praise, not a complaint
            complaint = not fine and (score <= -0.05 or bool(PROBLEM.search(low)))
            if complaint and score > -0.05:
                score = min(score, -0.3)   # a clear problem word outweighs a neutral tone
            prev = found.get(part)
            if prev is None or (complaint and not prev["complaint"]):
                found[part] = {"part": part, "keyword": m.group(1), "clause": clause, "sentiment": round(score, 3),
                               "complaint": complaint}
    return list(found.values())


def _since(vehicle_id: int, part: str) -> datetime:
    """Count complaints only after the car's last service (older ones were fixed)."""
    floor = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=LOOKBACK_DAYS)
    last = mysql.scalar("SELECT GREATEST(COALESCE(TIMESTAMP(Last_Service_Date), '2000-01-01'), "
                        "COALESCE((SELECT MAX(Resolved_At) FROM Service_Request WHERE Vehicle_ID = :v AND Part = :p), "
                        "'2000-01-01')) FROM Vehicle WHERE Vehicle_ID = :v", {"v": vehicle_id, "p": part})
    return max(floor, last) if isinstance(last, datetime) else floor


def raise_requests(vehicle_id: int, complaints: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """After a new comment: open (or update) a Service_Request for each part with enough complaints."""
    db = mongo.get_db()
    if db is None:
        return []
    actions = []
    for c in complaints:
        if not c["complaint"]:
            continue
        part = c["part"]
        docs = list(db.rating_comments.find(
            {"vehicle_id": vehicle_id, "created_at": {"$gte": _since(vehicle_id, part)},
             "parts": {"$elemMatch": {"part": part, "complaint": True}}},
            {"parts": 1, "comment": 1}).sort("created_at", -1))
        if len(docs) < COMPLAINTS_TO_OPEN:
            continue
        scores = [p["sentiment"] for d in docs for p in d.get("parts", []) if p["part"] == part and p["complaint"]]
        avg = round(sum(scores) / len(scores), 3)
        last = docs[0]["comment"][:250]
        # one open request per car and part (uq_request_one_open): a repeat updates the count
        mysql.execute(
            "INSERT INTO Service_Request (Vehicle_ID, Part, Mentions, Avg_Sentiment, Last_Comment) "
            "VALUES (:v, :p, :n, :s, :c) ON DUPLICATE KEY UPDATE Mentions = VALUES(Mentions), "
            "Avg_Sentiment = VALUES(Avg_Sentiment), Last_Comment = VALUES(Last_Comment)",
            {"v": vehicle_id, "p": part, "n": len(docs), "s": max(-1.0, min(1.0, avg)), "c": last})
        req_id = mysql.scalar("SELECT Request_ID FROM Service_Request WHERE Open_Key = :k", {"k": f"{vehicle_id}:{part}"})
        audit.log("service_request_raised", "Service_Request", int(req_id or 0), actor_type="system",
                  after={"vehicle_id": vehicle_id, "part": part, "mentions": len(docs)})
        actions.append({"action": "service_request", "vehicle_id": vehicle_id, "part": part, "mentions": len(docs)})
    return actions


def list_requests(status: str | None) -> list[dict[str, Any]]:
    rows = mysql.fetch_all(
        "SELECT sr.*, v.Reg_No, v.Type, v.Vehicle_Condition, v.Status AS Vehicle_Status, b.City, b.Branch_Name "
        "FROM Service_Request sr JOIN Vehicle v ON v.Vehicle_ID = sr.Vehicle_ID JOIN Branch b ON b.Branch_ID = v.Branch_ID "
        "WHERE (:s IS NULL OR sr.Status = :s) ORDER BY sr.Status = 'Open' DESC, sr.Mentions DESC, sr.Created_At DESC "
        "LIMIT 200", {"s": status})
    db = mongo.get_db()
    out = []
    for r in rows:
        evidence: list[str] = []
        if db is not None:
            for d in db.rating_comments.find(
                    {"vehicle_id": int(r["Vehicle_ID"]), "parts": {"$elemMatch": {"part": r["Part"], "complaint": True}}},
                    {"comment": 1}).sort("created_at", -1).limit(3):
                evidence.append(d["comment"])
        out.append({"request_id": int(r["Request_ID"]), "vehicle_id": int(r["Vehicle_ID"]), "reg_no": r["Reg_No"],
                    "type": r["Type"], "branch": r["Branch_Name"], "city": r["City"], "part": r["Part"],
                    "mentions": int(r["Mentions"]), "avg_sentiment": float(r["Avg_Sentiment"]),
                    "status": r["Status"], "created_at": r["Created_At"], "resolved_at": r["Resolved_At"],
                    "evidence": evidence or [r["Last_Comment"]]})
    return out


def dismiss(request_id: int, admin_id: int) -> int:
    n = mysql.execute("UPDATE Service_Request SET Status = 'Dismissed', Resolved_At = UTC_TIMESTAMP() "
                      "WHERE Request_ID = :r AND Status = 'Open'", {"r": request_id})
    if n:
        audit.log("service_request_dismissed", "Service_Request", request_id, actor_type="admin", actor_id=admin_id)
    return n
