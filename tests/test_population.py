import itertools
import random
import shutil
import tempfile
import unittest
from pathlib import Path

from hunter_tool import population as P
from hunter_tool.adf import SaveFile
from hunter_tool.game import find_saves


class ScoringTest(unittest.TestCase):
    def test_black_bear_ranges(self):
        sc = P.scoring("black_bear", P.MALE)
        self.assertEqual((sc.weight_low, sc.weight_high), (57.0, 290.0))
        self.assertAlmostEqual(sc.score_high, 24.0)
        go = P.scoring("black_bear", P.MALE, great_one=True)
        self.assertEqual(go.weight_low, 291.0)  # Great Ones start above the normal range

    def test_top_trophy_stays_natural(self):
        rng = random.Random(1)
        for species in ("black_bear", "red_deer", "bighorn_sheep", "roe_deer"):
            sc = P.scoring(species, P.MALE)
            for _ in range(200):
                w, s = P.top_trophy(sc, rng)
                self.assertLessEqual(w, sc.weight_high)
                self.assertGreaterEqual(w, sc.weight_high - 0.03 * (sc.weight_high - sc.weight_low) - 1e-6)
                self.assertLessEqual(s, sc.score_high)

    def test_females_without_trophy(self):
        self.assertFalse(P.scoring("red_deer", P.FEMALE).has_trophy)

    def test_medals(self):
        # Gray wolf (found in the game, 2026-12-12): females at most 35 points, diamond from 39 -> silver
        self.assertEqual(P.medals("gray_wolf"), [30.0, 32.0, 36.0, 39.0])
        self.assertEqual(P.best_medal("gray_wolf", P.FEMALE), P.SILVER)
        self.assertFalse(P.can_be_diamond("gray_wolf", P.FEMALE))
        self.assertTrue(P.can_be_diamond("gray_wolf", P.MALE))
        self.assertTrue(P.can_be_diamond("chamois", P.FEMALE))
        self.assertEqual(P.best_medal("red_deer", P.FEMALE), -1)
        self.assertEqual(P.medal_for("gray_wolf", 38.99), P.GOLD)

    def test_medal_floor(self):
        """Top animals always get the best medal of their sex and never land just below
        (gray wolf males: spread up to 38.9; Canada goose females: half were silver, not gold)."""
        rng = random.Random(2)
        self.assertEqual(P.medal_floor("gray_wolf", P.MALE), 39.0)
        self.assertEqual(P.medal_floor("gray_wolf", P.FEMALE), 32.0)
        self.assertIsNone(P.medal_floor("red_deer", P.FEMALE))
        for species in P._data()["species"]:
            for g in (P.MALE, P.FEMALE):
                sc, best = P.scoring(species, g), P.best_medal(species, g)
                if not (sc and sc.has_trophy and best is not None and best >= 0):
                    continue
                for _ in range(50):
                    w, s = P.top_trophy(sc, rng, P.medal_floor(species, g))
                    self.assertEqual(P.medal_for(species, s), best, (species, g, s))
                    self.assertLessEqual(s, sc.score_high)

    def test_reserve_table(self):
        names = P.species_names(0)
        self.assertEqual(names[0xD8B6A893], "red_deer")
        self.assertEqual(P.display_name("red_deer"), "Red Deer")


class SaveFileTest(unittest.TestCase):
    """Only runs if there are saves on this PC; works on a copy."""

    def setUp(self):
        saves = find_saves()
        files = P.population_files(saves[0].path) if saves else {}
        files = {r: f for r, f in files.items() if P.reserve_overview(f)}
        if not files:
            self.skipTest("no population files")
        self.tmp = Path(tempfile.mkdtemp())
        self.save = self.tmp / "save"
        shutil.copytree(saves[0].path, self.save)
        self.reserve = next(iter(files))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_roundtrip_identical(self):
        raw = P.population_files(self.save)[self.reserve].read_bytes()
        self.assertEqual(SaveFile.load(raw).to_bytes(), raw)

    def test_make_top_and_undo(self):
        path = P.population_files(self.save)[self.reserve]
        before = path.read_bytes()
        species = next(s for s in P.reserve_overview(path) if s.males >= 2 and P.scoring(s.species, P.MALE))
        ch = P.make_top_animals(self.save, self.tmp / "bk", self.reserve, species.species, P.MALE, 2,
                                random.Random(3))
        self.assertEqual(len(ch.animals), 2)
        self.assertNotEqual(path.read_bytes(), before)
        self.assertTrue(Path(ch.backup).exists())
        log = ch.save(self.tmp / "log")
        self.assertEqual(P.undo(self.save, self.tmp / "bk", P.Change.load(log)).restored, 2)
        self.assertEqual(path.read_bytes(), before)

    def test_make_great_one_and_undo(self):
        path = next((f for r, f in P.population_files(self.save).items()
                     if any(P.has_great_one(s.species) and s.males for s in P.reserve_overview(f))), None)
        if path is None:
            self.skipTest("no reserve with a Great One species")
        reserve = int(path.name.rsplit("_", 1)[1])
        species = next(s.species for s in P.reserve_overview(path) if P.has_great_one(s.species) and s.males)
        before = path.read_bytes()
        ch = P.make_top_animals(self.save, self.tmp / "bk", reserve, species, P.MALE, 1,
                                random.Random(5), great_one=True)
        self.assertTrue(ch.great_one)
        rec = ch.animals[0]
        go = next(a for a in P.animals(next(p for p in P.load(path)["Populations"] if p["species"] == species))
                  if a.seed == rec["new_seed"])
        sc = P.scoring(species, P.MALE, True)
        self.assertEqual(go.flags, 1)
        self.assertTrue(sc.weight_low <= go.weight <= sc.weight_high)
        self.assertTrue(sc.score_low <= go.score <= sc.score_high + 1e-3)
        self.assertIn(P.fur_for_seed(species, P.MALE, go.seed, True), [f["name"] for f in P._furs(species, P.MALE, True)])
        log = ch.save(self.tmp / "log")
        self.assertEqual(P.undo(self.save, self.tmp / "bk", P.Change.load(log)).restored, 1)
        self.assertEqual(path.read_bytes(), before)

    def test_all_males_great_ones_all_females_diamonds(self):
        """All males Great Ones, all females diamonds with rare furs, in one step."""
        found = None
        for r, f in P.population_files(self.save).items():
            for s in P.reserve_overview(f):
                sc_f = P.scoring(s.species, P.FEMALE)
                if P.has_great_one(s.species) and s.males and s.females and sc_f and sc_f.has_trophy:
                    found = (r, f, s)
                    break
            if found:
                break
        if found is None:
            self.skipTest("no Great One species with a female trophy")
        reserve, path, info = found
        before = path.read_bytes()
        rare = sorted({n for g in (P.MALE, P.FEMALE) for n in P.rare_furs(info.species, g)})
        ch = P.make_top_animals(self.save, self.tmp / "bk", reserve, info.species, P.MALE, 0,
                                random.Random(7), furs=rare, go_count=info.males,
                                dia={P.FEMALE: info.females})
        self.assertEqual(ch.go_count, info.males)
        self.assertEqual(ch.dia_by_gender(), {P.FEMALE: info.females})
        pop = next(p for p in P.load(path)["Populations"] if p["species"] == info.species)
        sc_f = P.scoring(info.species, P.FEMALE)
        for a in P.animals(pop):
            if a.gender == P.MALE:
                self.assertEqual(a.flags, 1)
            else:
                self.assertTrue(sc_f.weight_low <= a.weight <= sc_f.weight_high)
                self.assertGreaterEqual(a.score, sc_f.score_high - 1)
                self.assertIn(P.fur_for_seed(info.species, a.gender, a.seed), rare)
        log = ch.save(self.tmp / "log")
        P.undo(self.save, self.tmp / "bk", P.Change.load(log))
        self.assertEqual(path.read_bytes(), before)

    def test_great_ones_and_diamonds_together(self):
        """One step: 2 Great Ones + 3 diamonds + fur colors, no overlap, undo."""
        path = next((f for r, f in P.population_files(self.save).items()
                     if any(P.has_great_one(s.species) and s.males >= 6 for s in P.reserve_overview(f))), None)
        if path is None:
            self.skipTest("no reserve with a Great One species")
        reserve = int(path.name.rsplit("_", 1)[1])
        species = next(s.species for s in P.reserve_overview(path) if P.has_great_one(s.species) and s.males >= 6)
        furs = [o.name for o in P.fur_options(species) if o.rarity >= P.RARE]
        before = path.read_bytes()
        ch = P.make_top_animals(self.save, self.tmp / "bk", reserve, species, P.MALE, 3,
                                random.Random(11), furs=furs, go_count=2)
        self.assertEqual((ch.go_count, ch.dia_count), (2, 3))
        pop = next(p for p in P.load(path)["Populations"] if p["species"] == species)
        animals = {a.seed: a for a in P.animals(pop)}
        go_seeds = [r["new_seed"] for r in ch.animals if r.get("great_one")]
        self.assertEqual(len(set(go_seeds)), 2)
        for s in go_seeds:
            self.assertEqual(animals[s].flags, 1)
        for a in animals.values():
            if not a.flags and P.seed_from(species, a.gender, furs, random.Random(0)) is not None:
                self.assertIn(P.fur_for_seed(species, a.gender, a.seed), furs)
        log = ch.save(self.tmp / "log")
        self.assertEqual(P.undo(self.save, self.tmp / "bk", P.Change.load(log)).restored, len(ch.animals))
        self.assertEqual(path.read_bytes(), before)

    def test_rare_furs_with_top_and_undo(self):
        path = P.population_files(self.save)[self.reserve]
        before = path.read_bytes()
        species = next(s for s in P.reserve_overview(path) if s.males >= 2 and s.females
                       and P.rare_furs(s.species, P.MALE) and P.rare_furs(s.species, P.FEMALE))
        ch = P.make_top_animals(self.save, self.tmp / "bk", self.reserve, species.species, P.MALE, 2,
                                random.Random(7), rare=True)
        self.assertEqual(ch.top_count, 2)
        pop = next(p for p in P.load(path)["Populations"] if p["species"] == species.species)
        for a in P.animals(pop):
            if not a.flags:
                self.assertIn(P.fur_for_seed(a.species, a.gender, a.seed), P.rare_furs(a.species, a.gender))
        log = ch.save(self.tmp / "log")
        self.assertEqual(P.undo(self.save, self.tmp / "bk", P.Change.load(log)).restored, len(ch.animals))
        self.assertEqual(path.read_bytes(), before)

    def test_rare_furs_only(self):
        path = P.population_files(self.save)[self.reserve]
        species = next(s for s in P.reserve_overview(path) if P.rare_furs(s.species, P.MALE))
        ch = P.make_top_animals(self.save, self.tmp / "bk", self.reserve, species.species, P.MALE, 0,
                                random.Random(8), rare=True)
        self.assertEqual(ch.top_count, 0)
        self.assertTrue(all("new_seed" in r and "new_score" not in r for r in ch.animals))

    def test_chosen_furs_only(self):
        path = P.population_files(self.save)[self.reserve]
        species = next(s.species for s in P.reserve_overview(path) if len(P.fur_options(s.species)) >= 3)
        wanted = [o.name for o in P.fur_options(species)][:2]
        ch = P.make_top_animals(self.save, self.tmp / "bk", self.reserve, species, P.MALE, 0,
                                random.Random(11), furs=wanted)
        self.assertEqual(ch.furs, wanted)
        pop = next(p for p in P.load(path)["Populations"] if p["species"] == species)
        for a in P.animals(pop):
            r = next((x for x in ch.animals if x.get("new_seed") == a.seed), None)
            if r:  # only animals for whose sex one of the furs fits
                self.assertIn(P.fur_for_seed(species, a.gender, a.seed), wanted)

    def test_nothing_chosen(self):
        with self.assertRaises(P.PopulationError):
            P.make_top_animals(self.save, self.tmp / "bk", self.reserve, "red_deer", P.MALE, 0)

    def _three_changes(self):
        """Top animals, then rare furs for all, then a Great One (overlapping)."""
        path = next((f for r, f in P.population_files(self.save).items()
                     if any(P.has_great_one(s.species) and s.males >= 4 for s in P.reserve_overview(f))), None)
        if path is None:
            self.skipTest("no reserve with a Great One species")
        reserve = int(path.name.rsplit("_", 1)[1])
        species = next(s.species for s in P.reserve_overview(path)
                       if P.has_great_one(s.species) and s.males >= 4 and P.rare_furs(s.species, P.MALE))
        before = path.read_bytes()
        logs = []
        for i, kw in enumerate(({}, {"rare": True}, {"great_one": True})):
            n = 0 if kw.get("rare") else (1 if kw.get("great_one") else 3)
            ch = P.make_top_animals(self.save, self.tmp / "bk", reserve, species, P.MALE, n,
                                    random.Random(20 + i), **kw)
            logs.append(ch.save(self.tmp / "log"))
        return path, before, logs

    def _undo_in(self, logs, order):
        for i in order:
            later = [(l, P.Change.load(l)) for j, l in enumerate(logs) if j > i and l.exists()]
            P.undo(self.save, self.tmp / "bk", P.Change.load(logs[i]), [c for _, c in later])
            for l, c in later:
                c.write(l)
            P.mark_undone(logs[i])

    def test_undo_any_order(self):
        for order in itertools.permutations(range(3)):
            with self.subTest(order=order):
                shutil.rmtree(self.save)
                shutil.copytree(find_saves()[0].path, self.save)
                shutil.rmtree(self.tmp / "log", ignore_errors=True)
                path, before, logs = self._three_changes()
                self._undo_in(logs, order)
                self.assertEqual(path.read_bytes(), before)

    def test_history_newest_first(self):
        _, _, logs = self._three_changes()
        hist = P.history(self.tmp / "log")
        self.assertEqual([p for p, _ in hist], list(reversed(logs)))  # same second: _2, _3
        P.mark_undone(logs[1])
        self.assertEqual([p for p, _ in P.history(self.tmp / "log")], [logs[2], logs[0]])


class GreatOneTest(unittest.TestCase):
    def test_real_seeds_are_valid(self):
        # Computed in 32 bits every seed is valid (apc formula: only every second one).
        rng = random.Random(2)
        for _ in range(2000):
            self.assertTrue(0 <= P.seed_probability(rng.getrandbits(32)) < 1)

    def test_seed_for_every_rare_fur(self):
        rng = random.Random(3)
        for species in ("red_deer", "moose", "bighorn_sheep", "whitetail_deer"):
            for g in (P.MALE, P.FEMALE):
                for name in P.rare_furs(species, g):
                    self.assertEqual(P.fur_for_seed(species, g, P.seed_for_fur(species, g, name, rng)), name)

    def test_fur_options_complete(self):
        tiger = {o.label: o for o in P.fur_options("bengal_tiger")}
        self.assertIn("Pseudo-melanistic", tiger)
        self.assertIn("Orange", tiger)          # common furs are in the list too
        self.assertNotIn("King marked tiger", tiger)  # mission fur (weight 0) is not
        deer = P.fur_options("red_deer")
        self.assertEqual(deer[0].rarity, P.VERY_RARE)  # rarest first
        self.assertFalse(any("great_one" in o.name for o in deer))
        # every fur has a readable name
        for sp in P._data()["species"]:
            for o in P.fur_options(sp):
                self.assertNotEqual(o.label, o.name.replace("_", " ").capitalize(), (sp, o.name))

    def test_seed_from_respects_gender(self):
        rng = random.Random(9)
        sp, male_only = next((sp, o.name) for sp in P._data()["species"] for o in P.fur_options(sp)
                             if o.genders == {P.MALE})
        self.assertIsNone(P.seed_from(sp, P.FEMALE, [male_only], rng))
        self.assertEqual(P.fur_for_seed(sp, P.MALE, P.seed_from(sp, P.MALE, [male_only], rng)), male_only)

    def test_rare_furs_match_espis(self):
        labels = {P.fur_label(n) for n in P.rare_furs("red_deer", P.MALE)}
        self.assertEqual(labels, {"Piebald", "Albino", "Leucistic", "Erythristic", "Melanistic"})

    def test_species_with_great_one(self):
        self.assertTrue(P.has_great_one("moose"))
        self.assertTrue(P.has_great_one("whitetail_deer"))
        self.assertFalse(P.has_great_one("bighorn_sheep"))

    def test_known_fur_seed(self):
        # seen in the game: a bighorn sheep with this seed is black
        self.assertEqual(P.fur_for_seed("bighorn_sheep", P.MALE, 3517847031), "animal_visual_variation_black")

    def test_great_one_seed_gives_great_one_fur(self):
        rng = random.Random(1)
        for species in ("moose", "red_fox", "whitetail_deer", "pheasant"):
            seed = P.great_one_seed(species, rng)
            self.assertIsNotNone(P.fur_for_seed(species, P.MALE, seed, great_one=True))

    def test_great_one_only_for_males(self):
        with self.assertRaises(P.PopulationError):
            P.make_top_animals(Path("."), Path("."), 1, "moose", P.FEMALE, 1, great_one=True)


if __name__ == "__main__":
    unittest.main()
