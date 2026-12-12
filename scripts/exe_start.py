"""Entry point for the .exe (PyInstaller needs a file, not a package)."""

import sys

from hunter_tool.gui import main

sys.exit(main())
