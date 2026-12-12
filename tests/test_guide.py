import unittest

from hunter_tool import census, guide
from hunter_tool import population as P
from hunter_tool.game import find_saves


class NeedZoneTest(unittest.TestCase):
    def test_red_deer_hirschfelden(self):
        # Published times (gameplay.tips, older patch + newer comment): feed from 13:00, drink 06:00-10:30,
        # rest at night and around noon. In the file: 1 = feed, 2 = drink, 3 = rest.
        slots = [(s.start, s.end, s.kind) for s in guide.need_slots(0, "red_deer")]
        self.assertEqual(slots, [(21.0, 6.0, guide.REST), (6.0, 10.0, guide.DRINK),
                                 (10.0, 13.0, guide.REST), (13.0, 21.0, guide.FEED)])
        self.assertEqual(guide.overlap_hours(0, "red_deer"), 0.5)

    def test_every_schedule_covers_the_day(self):
        for r in guide.reserve_ids():
            for sp in guide.reserve_species(r):
                slots = guide.need_slots(r, sp)
                self.assertTrue(slots, (r, sp))
                self.assertAlmostEqual(sum(s.hours for s in slots), 24.0, msg=(r, sp))
                kinds = [s.kind for s in slots]
                self.assertTrue(set(kinds) <= {guide.FEED, guide.DRINK, guide.REST})
                # merged: two phases of the same need never follow each other (also across midnight)
                for a, b in zip(kinds, kinds[1:] + kinds[:1]):
                    if len(kinds) > 1:
                        self.assertNotEqual(a, b, (r, sp))

    def test_no_drink_for_rabbits(self):
        self.assertNotIn(guide.DRINK, {s.kind for s in guide.need_slots(0, "eu_rabbit")})


class DataTest(unittest.TestCase):
    def test_population_target(self):
        t = guide.population_target(0, "red_deer")
        self.assertEqual((t.males, t.females, t.solo_males), (200, 400, 100))

    def test_fur_odds_add_up(self):
        for sp in ("red_deer", "bighorn_sheep", "gray_wolf", "mallard"):
            odds = guide.fur_odds(sp)
            self.assertAlmostEqual(sum(o.male or 0 for o in odds), 100.0, places=6)
            self.assertAlmostEqual(sum(o.female or 0 for o in odds), 100.0, places=6)
            self.assertEqual([o.rarity for o in odds], sorted((o.rarity for o in odds), reverse=True))

    def test_senses(self):
        rd = guide.senses("red_deer")
        self.assertEqual(rd["dominant"], "Scent")
        self.assertEqual(guide.RATINGS[rd["scent"]], "Very good")
        self.assertEqual(guide.senses("eu_bison")["aggression_hard"], 0.5)
        self.assertEqual(guide.base()["vision"]["stand"]["zero_distance"], 200.0)

    def test_hunting_pressure(self):
        self.assertEqual(guide.hunting_pressure(),
                         {"dead_zone": 150, "structure_multiplier": 0.25, "bow_multiplier": 0.26})

    def test_articles(self):
        arts = guide.articles()
        self.assertGreaterEqual(len(arts), 6)
        for a in arts:
            self.assertTrue(a.facts)
            for f in a.facts:
                self.assertIn(f.source, guide.SOURCES)
                self.assertNotIn("{", f.text)  # every placeholder filled


class CensusTest(unittest.TestCase):
    """Only runs if there are saves on this PC; only reads."""

    def test_counts_match_overview(self):
        saves = find_saves()
        files = P.population_files(saves[0].path) if saves else {}
        files = {r: f for r, f in files.items() if P.reserve_overview(f)}
        if not files:
            self.skipTest("no population files")
        r, path = next(iter(files.items()))
        c = census.census(path)
        overview = {s.species: s for s in P.reserve_overview(path)}
        for s in c.species:
            if s.species in overview:
                self.assertEqual((s.males, s.females), (overview[s.species].males, overview[s.species].females))
            self.assertLessEqual(s.great_ones + s.diamonds, s.total)
            self.assertLessEqual(s.rare + s.very_rare, s.total)
        self.assertLessEqual(c.dead_cells, c.pressure_cells)
        self.assertIn(census.current_reserve(files), files)


if __name__ == "__main__":
    unittest.main()
