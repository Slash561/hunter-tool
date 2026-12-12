"""Detection of the game (Steam, Epic Games) and of the saves."""

import json
import tempfile
import unittest
from pathlib import Path

from hunter_tool import game


class EpicTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.install = self.dir / "Games" / "theHunterCotW"
        self.install.mkdir(parents=True)
        self.manifests = self.dir / "Manifests"
        self.manifests.mkdir()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def write(self, name: str, **data) -> None:
        (self.manifests / name).write_text(json.dumps(data), encoding="utf-8")

    def test_finds_game_by_exe(self) -> None:
        self.write("other.item", DisplayName="Fortnite", InstallLocation=str(self.dir), LaunchExecutable="x.exe")
        self.write("cotw.item", DisplayName="theHunter: Call of the Wild™", InstallLocation=str(self.install),
                   LaunchExecutable="theHunterCotW_F.exe", AppVersionString="2.1.0")
        g = game.find_epic_game(self.manifests)
        self.assertEqual(g.path, self.install)
        self.assertEqual(g.launcher, game.EPIC)
        self.assertEqual(g.version, "2.1.0")

    def test_missing_folder_or_broken_manifest(self) -> None:
        self.write("broken.item")
        (self.manifests / "broken.item").write_text("{not json", encoding="utf-8")
        self.assertIsNone(game.find_epic_game(self.manifests))
        self.assertIsNone(game.find_epic_game(self.dir / "nope"))


class SavesTest(unittest.TestCase):
    def test_steam_and_epic_newest_first(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            steam, epic = Path(tmp) / "steam", Path(tmp) / "epic"
            for root, account in ((steam, "76561190000000000"), (epic, "0a1b2c3d4e5f")):
                d = root / account
                d.mkdir(parents=True)
                (d / "animal_population_0").write_bytes(b"x")
            (steam / "empty").mkdir()  # empty folders don't count
            import os
            os.utime(steam / "76561190000000000" / "animal_population_0", (1, 1))
            saves = game.find_saves([(game.STEAM, steam), (game.EPIC, epic)])
            self.assertEqual([s.launcher for s in saves], [game.EPIC, game.STEAM])
            self.assertEqual(saves[0].population_files, 1)
            self.assertEqual(saves[1].folder_name, "Steam 76561190000000000")


if __name__ == "__main__":
    unittest.main()
