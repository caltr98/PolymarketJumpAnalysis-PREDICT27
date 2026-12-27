"""Compare the scheduled end with the game start for the sampled sports markets (public Gamma API)."""
import csv
import json
import subprocess
from collections import Counter
from datetime import datetime

URL = "https://gamma-api.polymarket.com/markets?closed=true&limit=100&"


def fetch(ids):
    query = "&".join("id=%s" % i for i in ids)
    return json.loads(subprocess.run(["curl", "-s", "-m", "30", URL + query], capture_output=True, check=True).stdout)


def seconds(text):
    text = text.replace("Z", "+00:00").replace(" ", "T")
    return datetime.fromisoformat(text + ":00" if text[-3] in "+-" else text).timestamp()


def hours_after_start(row, starts):
    start = starts.get(row["market"])
    return None if start is None else (float(row["end_s"]) - start) / 3600


def label(hours):
    names = [(None, "no game start recorded")]
    if hours is None:
        return names[0][1]
    return "end = start" if abs(hours) < 0.02 else "end before start" if hours < 0 else "0-12 h after" if hours <= 12 else "more than 12 h after"


rows = list(csv.DictReader(open("sports_sample.csv")))
found = [m for k in range(0, len(rows), 50) for m in fetch([r["market"] for r in rows[k:k + 50]])]
starts = {m["id"]: seconds(m["gameStartTime"]) for m in found if m.get("gameStartTime")}
markets, jumps = Counter(), Counter()
for r in rows:
    group = label(hours_after_start(r, starts))
    markets[group] += 1
    jumps[group] += int(r["late_jumps"])
print("sampled", len(rows), "found", len(found))
for group in markets:
    print("%-24s %4d markets (%.1f%%)  %5d late jumps (%.1f%%)" % (group, markets[group], 100 * markets[group] / len(rows), jumps[group], 100 * jumps[group] / sum(jumps.values())))
