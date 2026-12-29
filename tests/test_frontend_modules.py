"""
Checks of how the JavaScript modules of the web app fit together, which neither
the linter nor the server does: a mistake in an import stops the whole page.
"""

import re
from pathlib import Path
from unittest import TestCase

from tatc_app.main import STATIC_DIR

IMPORT = re.compile(r'^import \{([^}]*)\} from "([^"]+)";', re.M)
EXPORT = re.compile(r"^export (?:const|let|class|(?:async )?function) (\w+)", re.M)


class TestModules(TestCase):
    def setUp(self):
        self.sources = {
            path: path.read_text(encoding="utf-8") for path in STATIC_DIR.rglob("*.js")
        }
        self.imports = {
            path: {
                (path.parent / source).resolve(): {
                    name.strip() for name in names.split(",")
                }
                for names, source in IMPORT.findall(text)
            }
            for path, text in self.sources.items()
        }

    def test_imports(self):
        # every import is of the form above, of a name that its module exports
        for path, text in self.sources.items():
            lines = re.findall(r"^import\b", text, re.M)
            self.assertEqual(len(lines), len(self.imports[path]), path.name)
            for source, names in self.imports[path].items():
                with self.subTest(module=path.name, source=source.name):
                    self.assertIn(source, self.sources)
                    exported = set(EXPORT.findall(self.sources[source]))
                    self.assertLessEqual(names, exported)

    def test_no_cycles(self):
        # modules import only those below them, so none loads before what it uses
        done = set()

        def visit(path: Path, above: list) -> None:
            names = [p.name for p in [*above, path]]
            self.assertNotIn(path, above, f"import cycle: {' > '.join(names)}")
            if path not in done:
                for source in self.imports[path]:
                    visit(source, [*above, path])
                done.add(path)

        for path in self.sources:
            visit(path, [])

    def test_all_load(self):
        # main.js loads every module
        loaded = set()
        waiting = [STATIC_DIR / "main.js"]
        while waiting:
            path = waiting.pop()
            if path not in loaded:
                loaded.add(path)
                waiting.extend(self.imports[path])
        self.assertEqual(loaded, set(self.sources))
