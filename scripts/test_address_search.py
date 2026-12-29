"""Check scripts/address_search.py against a small file that this script builds.

The checks need no download, no package, and no other server.

Run with:  python3 scripts/test_address_search.py
"""
import http.client
import json
import tempfile
import threading
import unittest
from collections import defaultdict
from pathlib import Path

import address_search
import build_addresses
import plan_filter


def small_file(path):
    streets = defaultdict(build_addresses.Street)

    def points(name, city, numbers):
        street = streets[(" ".join(address_search.index_words(name)), city)]
        street.names[name] += 1
        street.numbers.update(numbers)

    points("Peachtree Street NE", "Atlanta", {100: (33.7600, -84.3870), 102: (33.7602, -84.3870)})
    points("North Avenue NE", "Atlanta", {650: (33.7710, -84.3650)})
    points("Martin Luther King Jr Drive SW", "Atlanta", {810: (33.7540, -84.4140)})
    points("Main Street", "Palmetto", {10: (33.5180, -84.6690)})
    block = streets[("main st", "Forest Park")]
    block.names["Main Street"] += 1
    block.blocks.append((101, 199, [(33.6200, -84.3700), (33.6210, -84.3700)]))
    places = [
        {"name": name, "category": category, "address": address, "city": "Atlanta", "at": at}
        for name, category, address, at in (
            ("Georgia Aquarium", "aquarium", "225 Baker St NW", (33.7634, -84.3951)),
            ("Manuel's Tavern", "restaurant", "602 N Highland Ave NE", (33.7707, -84.3528)),
            ("Café Lafayette", "restaurant", "1 Test Rd", (33.7700, -84.3700)),
        )]
    build_addresses.write(streets, places, Path(path))


class AddressSearchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        path = Path(cls.directory.name) / "addresses.db"
        small_file(path)
        cls.search = address_search.AddressSearch(path)
        handler = type("Handler", (plan_filter.Handler,), {"plan_filter": cls.search})
        cls.server = plan_filter.Server(("127.0.0.1", 0), handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        while not cls.search.pool.empty():
            cls.search.pool.get().close()
        cls.directory.cleanup()

    def call(self, path, body, method="POST", kind="application/json"):
        client = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        try:
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            client.request(method, path, data, {"Content-Type": kind})
            response = client.getresponse()
            return response.status, json.loads(response.read())
        finally:
            client.close()

    def find(self, text):
        status, answer = self.call("/search", {"text": text})
        self.assertEqual(status, 200, answer)
        return answer["places"]

    def assertFirst(self, text, label):
        places = self.find(text)
        self.assertTrue(places, f"no result for {text!r}")
        self.assertEqual(places[0]["label"], label)
        return places[0]

    def test_address(self):
        place = self.assertFirst("650 north ave", "650 North Avenue NE")
        self.assertEqual((place["lat"], place["lon"], place["sub"]), (33.771, -84.365, "Atlanta"))

    def test_full_mail_address(self):
        self.assertFirst("650 North Avenue NE Apt 4, Atlanta, GA 30308", "650 North Avenue NE")

    def test_half_typed_words(self):
        self.assertFirst("100 peachtr", "100 Peachtree Street NE")
        self.assertFirst("650 north aven", "650 North Avenue NE")

    def test_typing_errors(self):
        self.assertFirst("100 peachtere st", "100 Peachtree Street NE")
        self.assertFirst("georga aquarum", "Georgia Aquarium")

    def test_exact(self):
        for text, exact in (("650 north ave", True), ("manuels", True), ("manuals tavern", False),
                            ("100 peach tree st", False), ("qqqqqq", False)):
            self.assertIs(self.call("/search", {"text": text})[1]["exact"], exact, text)

    def test_two_words_for_one(self):
        self.assertFirst("100 peach tree st", "100 Peachtree Street NE")

    def test_short_names(self):
        self.assertFirst("810 mlk jr dr", "810 Martin Luther King Jr Drive SW")

    def test_punctuation_and_accents(self):
        self.assertFirst("manuels tavern", "Manuel's Tavern")
        self.assertFirst("cafe lafayette", "Café Lafayette")

    def test_city_selects_the_street(self):
        self.assertEqual(self.assertFirst("10 main st palmetto", "10 Main Street")["sub"], "Palmetto")

    def test_number_between_the_ends_of_a_block(self):
        place = self.assertFirst("150 main st forest park", "150 Main Street")
        self.assertIn("approximate", place["sub"])
        self.assertAlmostEqual(place["lat"], 33.6205, places=4)

    def test_nearest_number(self):
        self.assertIn("approximate", self.assertFirst("108 peachtree st", "108 Peachtree Street NE")["sub"])

    def test_number_that_the_street_does_not_have(self):
        place = self.assertFirst("9999 peachtree st", "Peachtree Street NE")
        self.assertIn("does not have number 9999", place["sub"])

    def test_unknown_street_gives_no_other_street(self):
        self.assertEqual(self.find("650 glenivy ne atlanta"), [])

    def test_no_result(self):
        for text in ("", "   ", "한국", "qqqqqq", '"', "* OR *", "NEAR(a b)", "' ; DROP TABLE entry"):
            self.assertEqual(self.find(text), [], text)

    def test_reverse(self):
        _, answer = self.call("/reverse", {"lat": 33.77101, "lon": -84.36502})
        self.assertEqual(answer["places"][0]["label"], "650 North Avenue NE")
        _, answer = self.call("/reverse", {"lat": 33.6205, "lon": -84.3701})
        self.assertEqual(answer["places"][0]["label"], "Main Street")
        self.assertEqual(self.call("/reverse", {"lat": 34.5, "lon": -85})[1]["places"], [])

    def test_refused_requests(self):
        for expected, path, body, more in (
            (404, "/other", {"text": "a"}, {}),
            (405, "/search", {"text": "a"}, {"method": "PUT"}),
            (415, "/search", {"text": "a"}, {"kind": "text/plain"}),
            (400, "/search", b"{", {}),
            (400, "/search", {"text": 5}, {}),
            (400, "/search", {"text": "a" * 201}, {}),
            (400, "/search", {"text": "a", "more": 1}, {}),
            (400, "/reverse", {"lat": "1", "lon": 2}, {}),
            (400, "/reverse", b'{"lat": NaN, "lon": 2}', {}),
            (413, "/search", {"text": "a" * 5000}, {}),
        ):
            with self.subTest(path=path, body=str(body)[:40]):
                self.assertEqual(self.call(path, body, **more)[0], expected)


if __name__ == "__main__":
    unittest.main()
