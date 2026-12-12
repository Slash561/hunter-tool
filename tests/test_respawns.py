import json
import tempfile
import unittest
from pathlib import Path

from hunter_tool import population, respawns

M, F = population.MALE, population.FEMALE


def snap(animals: dict, queue: list, species: str = "red_deer") -> dict:
    return {"reserve": 0, "species": {species: {"animals": {str(k): v for k, v in animals.items()},
                                                "queue": [list(e) for e in queue]}}}


class CompareTests(unittest.TestCase):
    def test_replacement_seen_in_list(self):
        old = snap({1: [M, 200.0, 200.0, 0], 2: [F, 120.0, 0.0, 0]}, [(M, 210.0, 230.0)])
        new = snap({1: [M, 200.0, 200.0, 0], 2: [F, 120.0, 0.0, 0], 3: [M, 180.0, 170.0, 0]}, [])
        ev = respawns.compare(old, new, "2026-12-12T20:00:00")
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0]["harvested"], {"weight": 210.0, "score": 230.0})
        self.assertEqual(ev[0]["replacement"]["weight"], 180.0)
        self.assertEqual(ev[0]["replacement"]["seen"], "list")
        self.assertFalse(ev[0].get("ambiguous"))

    def test_replacement_shot_before_it_was_seen(self):
        # the queued male left, a new harvest appeared whose animal was never in the old list
        old = snap({1: [M, 200.0, 200.0, 0]}, [(M, 210.0, 230.0)])
        new = snap({1: [M, 200.0, 200.0, 0]}, [(M, 190.0, 180.0)])
        ev = respawns.compare(old, new, "t")
        self.assertEqual(ev[0]["replacement"]["seen"], "harvested")
        self.assertEqual(ev[0]["replacement"]["weight"], 190.0)

    def test_harvest_of_a_known_animal_is_no_replacement(self):
        old = snap({1: [M, 200.0, 200.0, 0]}, [(M, 210.0, 230.0)])
        new = snap({}, [(M, 200.0, 200.0)])  # animal 1 shot, the old entry replaced, replacement not saved yet
        self.assertEqual(respawns.compare(old, new, "t"), [])

    def test_same_sex_twice_is_ambiguous(self):
        old = snap({}, [(M, 210.0, 230.0), (M, 150.0, 120.0)])
        new = snap({5: [M, 160.0, 140.0, 0], 6: [M, 230.0, 260.0, 0]}, [])
        ev = respawns.compare(old, new, "t")
        self.assertEqual(len(ev), 2)
        self.assertTrue(all(e["ambiguous"] for e in ev))
        self.assertEqual(respawns.summarize(ev).compared, 0)

    def test_sex_must_match(self):
        old = snap({}, [(M, 210.0, 230.0)])
        new = snap({5: [F, 120.0, 0.0, 0]}, [])
        self.assertEqual(respawns.compare(old, new, "t"), [])

    def test_mass_change_is_skipped(self):
        old = snap({i: [M, 200.0, 200.0, 0] for i in range(30)}, [(M, 210.0, 230.0)])
        new = snap({i + 100: [M, 200.0, 200.0, 0] for i in range(30)}, [])
        self.assertEqual(respawns.compare(old, new, "t"), [])


class SummaryTests(unittest.TestCase):
    def test_counts(self):
        sc = population.scoring("red_deer", M)
        top = population.medals("red_deer")[population.DIAMOND] + 1
        heavy = sc.weight_high
        ev = [
            {"species": "red_deer", "gender": M, "harvested": {"weight": sc.weight_low, "score": 1},
             "replacement": {"weight": heavy, "score": top, "great_one": False, "fur": None, "rarity": 3,
                             "seen": "list"}},
            {"species": "red_deer", "gender": M, "harvested": {"weight": heavy, "score": top},
             "replacement": {"weight": sc.weight_low, "score": 1, "great_one": True, "fur": None, "rarity": 0,
                             "seen": "list"}},
        ]
        s = respawns.summarize(ev)
        self.assertEqual((s.count, s.compared, s.heavier, s.lighter), (2, 1, 1, 0))
        self.assertEqual((s.diamonds, s.great_ones, s.rare_furs, s.fur_known), (1, 1, 1, 2))
        self.assertAlmostEqual(s.harvested_pos, 0.0)
        self.assertAlmostEqual(s.replacement_pos, 1.0)


class LogTests(unittest.TestCase):
    def test_observe_real_file(self):
        """Uses a real population file from the save, if there is one."""
        from hunter_tool.game import find_saves
        saves = find_saves()
        files = population.population_files(saves[0].path) if saves else {}
        if not files:
            self.skipTest("no save on this PC")
        path = min(files.values(), key=lambda f: f.stat().st_size)
        with tempfile.TemporaryDirectory() as tmp:
            log = respawns.Log(Path(tmp))
            self.assertEqual(log.observe(path), [])   # first time: only the baseline
            self.assertTrue(log.known(path))
            self.assertEqual(log.observe(path), [])   # unchanged: skipped
            state = json.loads((Path(tmp) / "state.json").read_text(encoding="utf-8"))
            self.assertIn(path.name.rsplit("_", 1)[1], state)
            self.assertEqual(log.events(), [])


if __name__ == "__main__":
    unittest.main()
