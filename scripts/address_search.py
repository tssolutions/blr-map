"""Find addresses and places in metro Atlanta for the app.

The service reads one SQLite file, which scripts/build_addresses.py makes.
It sends nothing to other servers, and it writes no search text to a log.

Requests:  POST /search   {"text": "650 north ave"}
           POST /reverse  {"lat": 33.7726, "lon": -84.3655}
           Both need Content-Type: application/json.
Response:  {"places": [{"label": "650 North Avenue NE", "sub": "Atlanta",
           "lat": 33.77241, "lon": -84.3658}], "exact": true}, best first.
           "exact" is false if the first place matches only after a change
           to the text, such as the correction of a typing error. /reverse
           gives one place, or none if no address is near. If the service refuses
           the request, the response is {"error": "..."} with an HTTP status
           of 400 or more.

The service listens on the loopback address only. It needs Python 3.9 or
later and no package. scripts/dev_server.py uses the same code.

Run with:  python3 scripts/address_search.py [--port 8082] [--db build/addresses.db]
Check with:  python3 scripts/test_address_search.py
"""
import argparse
import json
import math
import queue
import re
import sqlite3
import struct
import sys
import unicodedata
from bisect import bisect_left
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path

# "python3 -I" does not put the directory of the script on the path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import plan_filter  # noqa: E402
from plan_filter import Refused  # noqa: E402

DB = Path(__file__).resolve().parent.parent / "build" / "addresses.db"
SEARCH, REVERSE = "/search", "/reverse"
MAX_TEXT = 200  # characters
MAX_WORDS = 10
LIMIT = 6  # places in one answer
CANDIDATES = 300  # rows that one query gives to the ranking
CONNECTIONS = 4
REVERSE_LIMIT = 200  # metres
NEAR_NUMBER = 100  # A house number this near to a known one is on the same or the next block.

# The index holds the short form. People type both.
SHORT = {
    "street": "st", "saint": "st", "avenue": "ave", "av": "ave", "road": "rd", "drive": "dr", "lane": "ln",
    "court": "ct", "circle": "cir", "place": "pl", "boulevard": "blvd", "parkway": "pkwy", "highway": "hwy",
    "terrace": "ter", "trail": "trl", "square": "sq", "expressway": "expy", "crossing": "xing", "point": "pt",
    "pointe": "pt", "northeast": "ne", "northwest": "nw", "southeast": "se", "southwest": "sw", "north": "n",
    "south": "s", "east": "e", "west": "w", "mount": "mt", "fort": "ft", "center": "ctr", "centre": "ctr",
    "junior": "jr", "first": "1st", "second": "2nd", "third": "3rd", "fourth": "4th", "fifth": "5th",
    "sixth": "6th", "seventh": "7th", "eighth": "8th", "ninth": "9th", "tenth": "10th", "eleventh": "11th",
    "twelfth": "12th", "thirteenth": "13th", "fourteenth": "14th", "fifteenth": "15th", "sixteenth": "16th",
    "seventeenth": "17th",
}
DIRECTIONS = {"n", "s", "e", "w", "ne", "nw", "se", "sw"}
FILLER = {"a", "and", "at", "in", "of", "on", "the", "to"}
STATE = {"ga", "georgia", "usa"}
UNIT = re.compile(r"(?:\b(?:apt|apartment|unit|suite|ste|bldg|floor)\b\.?|#)\s*[\w-]*", re.IGNORECASE)


def raw_words(text):
    """Split text into lower-case words with no accents and no punctuation."""
    text = unicodedata.normalize("NFD", text)
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    words = re.sub(r"[^a-z0-9]+", " ", re.sub(r"['’.]", "", text)).split()
    return [part for w in words for part in (("martin", "luther", "king") if w == "mlk" else (w,))]


def index_words(text):
    """The words of a name in the form that the index holds.

    scripts/build_addresses.py uses this function. If you change it, or the
    tables above, build the file again.
    """
    words = raw_words(text)
    return [SHORT.get(w, w) for w in words if w not in FILLER] or words


@lru_cache(maxsize=4096)
def short_forms(typed):
    """The short forms that a typed word can stand for: "aven" is the start of "avenue", so "ave"."""
    return frozenset(brief for long, brief in SHORT.items() if long.startswith(typed)) if len(typed) > 1 else frozenset()


def cell(lat, lon):
    """The number of the grid square of a position. A square is approximately 220 m by 190 m."""
    return math.floor(lat * 500) * 1000000 + math.floor(lon * 500) + 500000


def near_cells(lat, lon):
    middle = cell(lat, lon)
    return [middle + dy * 1000000 + dx for dy in (-1, 0, 1) for dx in (-1, 0, 1)]


def metres(lat1, lon1, lat2, lon2):
    return math.hypot((lat1 - lat2) * 110950, (lon1 - lon2) * 111320 * math.cos(math.radians(33.76)))


def unpack(line):
    """Decode a line from the file: pairs of latitude and longitude."""
    numbers = struct.unpack(f"<{len(line) // 4}i", line)
    return [(numbers[i] / 1e5, numbers[i + 1] / 1e5) for i in range(0, len(numbers), 2)]


def along(points, share):
    """The position at a share (0 to 1) of the length of a line."""
    lengths = [metres(*a, *b) for a, b in zip(points, points[1:])]
    left = share * sum(lengths)
    for (a, b), length in zip(zip(points, points[1:]), lengths):
        if left <= length and length:
            return a[0] + (b[0] - a[0]) * left / length, a[1] + (b[1] - a[1]) * left / length
        left -= length
    return points[-1]


def errors_to_prefix(typed, word):
    """Count the typing errors between the typed word and the start of a word. A swap of two letters is one."""
    before, row = None, list(range(len(word) + 1))
    for i, a in enumerate(typed, 1):
        new = [i]
        for j, b in enumerate(word, 1):
            cost = min(row[j] + 1, new[j - 1] + 1, row[j - 1] + (a != b))
            if i > 1 and j > 1 and a == word[j - 2] and typed[i - 2] == b:
                cost = min(cost, before[j - 2] + 1)
            new.append(cost)
        before, row = row, new
    return min(row)


class Vocabulary:
    """All words in the index, with a search that accepts typing errors."""

    def __init__(self, counts):
        self.counts = counts
        self.words = sorted(counts)
        self.by_pair = defaultdict(list)
        for i, word in enumerate(self.words):
            for pair in self.pairs(word):
                self.by_pair[pair].append(i)

    @staticmethod
    def pairs(word):
        return {word[i:i + 2] for i in range(len(word) - 1)} | {"^" + word[0]}

    def has_prefix(self, text):
        i = bisect_left(self.words, text)
        return i < len(self.words) and self.words[i].startswith(text)

    def similar(self, typed, limit=8):
        """Return {word: number of errors} for the words nearest to the typed word."""
        if len(typed) < 3 or any(c.isdigit() for c in typed):
            return {}
        allowed = 1 if len(typed) < 8 else 2
        shared = Counter()
        for pair in self.pairs(typed):
            shared.update(self.by_pair.get(pair, ()))
        found = []
        for i, _ in shared.most_common(400):
            word = self.words[i]
            errors = errors_to_prefix(typed, word)
            if errors <= allowed:
                found.append((errors, abs(len(word) - len(typed)), -self.counts[word], word))
        return {word: errors for errors, _, _, word in sorted(found)[:limit]}


class AddressSearch:
    """The search in one file. It is safe to use from many threads.

    db: the path of the SQLite file.
    """

    def __init__(self, db=DB):
        if not Path(db).exists():
            raise SystemExit(f"{db} does not exist. Run scripts/build_addresses.py first.")
        self.pool = queue.Queue()
        for _ in range(CONNECTIONS):
            self.pool.put(sqlite3.connect(f"file:{db}?mode=ro", uri=True, check_same_thread=False))
        with_words = self.pool.get()
        self.vocabulary = Vocabulary(dict(with_words.execute("SELECT word, count FROM word")))
        self.last_id = with_words.execute("SELECT max(id) FROM entry").fetchone()[0]
        self.pool.put(with_words)

    # ------------------------------------------------------------ text search

    def choices(self, word):
        """The words of the index that a typed word can be the start of, as {FTS term: cost}."""
        short = SHORT.get(word, word)
        terms = {f'"{short}"': 0.0}
        if len(word) > 1 or word.isalpha():
            terms[f'"{word}"*'] = 0.1
        for brief in short_forms(word):
            terms.setdefault(f'"{brief}"', 0.05)
        return terms

    def rows(self, db, groups):
        query = " AND ".join("(" + " OR ".join(group) + ")" for group in groups)
        # The ids are in order of importance, so the first rows are the best.
        return db.execute(
            "SELECT id, kind, name, sub, words, area, lat, lon FROM entry WHERE id IN"
            " (SELECT rowid FROM entry_text WHERE entry_text MATCH ? ORDER BY rowid LIMIT ?)",
            (query, CANDIDATES)).fetchall()

    def candidates(self, db, typed):
        """Return the rows that match all typed words, and {typed word: {index word: errors}} for misspelled words."""
        exact = [[f'"{SHORT.get(w, w)}"'] for w in typed[:-1]] + [list(self.choices(typed[-1]))]
        found = {row[0]: row for row in self.rows(db, exact)}
        for row in self.rows(db, [list(self.choices(w)) for w in typed]):
            found[row[0]] = row
        if found:
            return list(found.values()), {}
        # Correct the words that no name has. If each word exists, one of them can still be wrong.
        unknown = [w for w in typed if not self.vocabulary.has_prefix(SHORT.get(w, w))]
        similar = {w: self.vocabulary.similar(w) for w in (unknown or typed)}
        groups = [[*self.choices(w), *(f'"{s}"' for s in similar.get(w, ()))] for w in typed]
        return self.rows(db, groups), similar

    @staticmethod
    def word_cost(typed, words, similar):
        short = SHORT.get(typed, typed)
        if short in words:
            return 0.0
        costs = [similar[w] for w in words if w in similar]
        if any(w.startswith(typed) for w in words):
            costs.append(0.1)
        if any(brief in words for brief in short_forms(typed)):
            costs.append(0.05)
        return min(costs, default=math.inf)

    def cost(self, row, typed, similar):
        """How badly a row matches: 0 is a perfect match, and 1 is one typing error."""
        words, area = row[4].split(), row[5].split()
        total = 0.02 * max(0, len(words) - len(typed))
        for i, word in enumerate(typed):
            in_name = self.word_cost(word, words, similar.get(word, {}))
            total += min(in_name, 0.15 + self.word_cost(word, area, similar.get(word, {})))
            if i == 0 and self.word_cost(word, words[:1], similar.get(word, {})) > in_name:
                total += 0.2
        return total + 0.4 * row[0] / self.last_id

    def locate(self, db, street, number):
        """Return (lat, lon, is exact) of a house number on a street, or None if no known number is near it."""
        hit = db.execute("SELECT lat, lon FROM number WHERE street = ? AND number = ?", (street, number)).fetchone()
        if hit:
            return hit[0] / 1e5, hit[1] / 1e5, True
        # The Census gives the first and the last number on each side of a block.
        hit = db.execute(
            "SELECT first, last, line FROM block WHERE street = ? AND ? BETWEEN min(first, last) AND max(first, last)"
            " ORDER BY abs(first - ?) % 2, abs(last - first) LIMIT 1", (street, number, number)).fetchone()
        if hit:
            first, last, line = hit
            share = (number - first) / (last - first) if last != first else 0.5
            return (*along(unpack(line), share), False)
        near = db.execute(
            "SELECT abs(number - ?), lat, lon FROM number WHERE street = ? AND number BETWEEN ? AND ?"
            " ORDER BY 1 LIMIT 1", (number, street, number - NEAR_NUMBER, number + NEAR_NUMBER)).fetchone()
        if near:
            return near[1] / 1e5, near[2] / 1e5, False
        near = db.execute(
            "SELECT min(abs(first - ?), abs(last - ?)), abs(first - ?) < abs(last - ?), line FROM block"
            " WHERE street = ? ORDER BY 1 LIMIT 1", (number, number, number, number, street)).fetchone()
        if near and near[0] <= NEAR_NUMBER:
            return (*unpack(near[2])[0 if near[1] else -1], False)
        return None

    def attempt(self, db, typed):
        """Search for the typed words. Return a list of (cost, place, True if no word needed a correction)."""
        results = []
        if len(typed) > 1 and re.fullmatch(r"\d{1,5}", typed[0]):
            number, street_words = int(typed[0]), typed[1:]
            rows, similar = self.candidates(db, street_words)
            for row in rows:
                if row[1] != "street":
                    continue
                cost = self.cost(row, street_words, similar)
                at = self.locate(db, row[0], number)
                if at:
                    note = "" if at[2] else " (approximate position)"
                    results.append((cost - (0.6 if at[2] else 0.4),
                                    self.place(f"{number} {row[2]}", row[3] + note, at[0], at[1]), not similar))
                else:
                    results.append((cost + 1.2, self.place(
                        row[2], f"{row[3]}. This list does not have number {number}.", row[6] / 1e5, row[7] / 1e5),
                        not similar))
        rows, similar = self.candidates(db, typed)
        for row in rows:
            sub = f"Street, {row[3]}" if row[1] == "street" else row[3]
            place = self.place(row[2], sub, row[6] / 1e5, row[7] / 1e5)
            results.append((self.cost(row, typed, similar), place, not similar))
        return [r for r in results if r[0] < math.inf]

    @staticmethod
    def place(label, sub, lat, lon):
        return {"label": label, "sub": sub, "lat": round(lat, 5), "lon": round(lon, 5)}

    def joined(self, typed):
        """The typed words with two of them as one word: "peach tree" can be "peachtree"."""
        for i in range(len(typed) - 1):
            joined = typed[i] + typed[i + 1]
            if joined in self.vocabulary.counts:
                yield typed[:i] + [joined] + typed[i + 2:]

    def search(self, db, text):
        """Return the places that match a text, best first, and True if the first one is an exact match."""
        words = raw_words(UNIT.sub(" ", text))
        # The state and the ZIP code at the end add nothing: the city is in the index.
        while len(words) > 2 and (words[-1] in STATE or re.fullmatch(r"3[01]\d{3}", words[-1])):
            words.pop()
        typed = [w for w in words if w not in FILLER][:MAX_WORDS] or words[:MAX_WORDS]
        if not typed:
            return [], False
        results = self.attempt(db, typed)
        for variant in self.joined(typed):
            results += [(cost + 0.2, place, False) for cost, place, _ in self.attempt(db, variant)]
        if not results and len(typed) > 2:
            # Leave out one word, the last one first. Keep the name of the street:
            # without it, the result is the same number on a different street.
            keep = 1
            if typed[0].isdigit():
                keep = 3 if SHORT.get(typed[1], typed[1]) in DIRECTIONS else 2
            shorter = (typed[:i] + typed[i + 1:] for i in range(len(typed) - 1, keep - 1, -1))
            results = next(filter(None, (self.attempt(db, words) for words in shorter)), [])
            results = [(cost, place, False) for cost, place, _ in results]
        results.sort(key=lambda r: r[0])
        places = []
        for _, place, _ in results:
            same = any(p["label"].lower() == place["label"].lower()
                       and metres(p["lat"], p["lon"], place["lat"], place["lon"]) < 300 for p in places)
            if not same:
                places.append(place)
            if len(places) == LIMIT:
                break
        return places, bool(results) and results[0][2]

    # ------------------------------------------------------------ reverse search

    def reverse(self, db, lat, lon):
        """Return the address nearest to a position, or the nearest street, as a list with one place or none."""
        cells = near_cells(lat, lon)
        marks = ",".join("?" * len(cells))
        best = min(
            ((metres(lat, lon, a / 1e5, o / 1e5), number, name, city, a, o) for number, name, city, a, o in db.execute(
                "SELECT n.number, e.name, e.sub, n.lat, n.lon FROM number n JOIN entry e ON e.id = n.street"
                f" WHERE n.cell IN ({marks})", cells)), default=None)
        if best and best[0] <= REVERSE_LIMIT:
            return [self.place(f"{best[1]} {best[2]}", best[3], best[4] / 1e5, best[5] / 1e5)]
        best = None
        for name, city, line in db.execute(
                "SELECT e.name, e.sub, b.line FROM block_cell c JOIN block b ON b.id = c.block"
                f" JOIN entry e ON e.id = b.street WHERE c.cell IN ({marks})", cells):
            points = unpack(line)
            for share in (0, 0.25, 0.5, 0.75, 1):
                at = along(points, share)
                gap = metres(lat, lon, *at)
                if gap <= REVERSE_LIMIT and (best is None or gap < best[0]):
                    best = gap, name, city, at
        return [self.place(best[1], f"Street, {best[2]}", *best[3])] if best else []

    # ------------------------------------------------------------ requests

    def answer(self, method, path, headers, body_file):
        """Answer one HTTP request. See plan_filter.Filter.answer for the arguments and the result."""
        try:
            body = plan_filter.read_body(method, path, {SEARCH, REVERSE}, headers, body_file)
            try:
                request = json.loads(body.decode("utf-8"))
            except (ValueError, RecursionError):
                raise Refused(400, "the body must be JSON") from None
            keys = {"text"} if path == SEARCH else {"lat", "lon"}
            if not isinstance(request, dict) or set(request) != keys:
                raise Refused(400, f"the body must have {' and '.join(sorted(keys))}, and nothing else")
            if path == SEARCH:
                text = request["text"]
                if not isinstance(text, str) or len(text) > MAX_TEXT:
                    raise Refused(400, f'"text" must be text of {MAX_TEXT} characters or fewer')
                work = self.search, (text,)
            else:
                work = self.reverse, (plan_filter._coordinate(request["lat"], 90, "lat"),
                                      plan_filter._coordinate(request["lon"], 180, "lon"))
            try:
                db = self.pool.get(timeout=2)
            except queue.Empty:
                raise Refused(503, "the address search is busy") from None
            try:
                found = work[0](db, *work[1])
            finally:
                self.pool.put(db)
            places, exact = found if path == SEARCH else (found, True)
            return 200, json.dumps({"places": places, "exact": exact}).encode("ascii")
        except Refused as refused:
            status, reason = refused.status, refused.reason
        except Exception as error:
            status, reason = 500, f"the address search failed ({type(error).__name__})"
        if status >= 500:
            # Keep the text of a search out of the log.
            print(f"address search: {status} {reason}", file=sys.stderr, flush=True)
        return status, json.dumps({"error": reason}).encode("ascii")


def main():
    """Serve the search on the loopback address until the process stops."""
    parser = argparse.ArgumentParser(description="Find addresses and places in metro Atlanta.")
    parser.add_argument("--port", type=int, default=8082, help="port on the loopback address (default 8082)")
    parser.add_argument("--db", default=DB, help=f"file from scripts/build_addresses.py (default {DB})")
    args = parser.parse_args()
    plan_filter.Handler.plan_filter = AddressSearch(args.db)
    server = plan_filter.Server(("127.0.0.1", args.port), plan_filter.Handler)
    print(f"address search: http://127.0.0.1:{args.port}{SEARCH}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
