import unittest

from hunter_tool import vdf

SAMPLE = r'''
"libraryfolders"
{
	// Kommentar
	"0"
	{
		"path"		"C:\\Program Files (x86)\\Steam"
		"apps" { "228980" "1" }
	}
	"1"
	{
		"path"		"D:\\SteamLibrary"
		"apps" { "518790" "132032555315" }
	}
}
'''


class VdfTest(unittest.TestCase):
    def test_parse_nested_and_escapes(self):
        data = vdf.parse(SAMPLE)
        self.assertEqual(data["libraryfolders"]["1"]["path"], "D:\\SteamLibrary")
        self.assertEqual(data["libraryfolders"]["1"]["apps"]["518790"], "132032555315")

    def test_get_ci(self):
        data = vdf.parse('"AppState" { "BuildID" "27286122" }')
        self.assertEqual(vdf.get_ci(data, "appstate", "buildid"), "27286122")
        self.assertIsNone(vdf.get_ci(data, "appstate", "fehlt"))


if __name__ == "__main__":
    unittest.main()
