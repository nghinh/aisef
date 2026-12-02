"""Kill-set closure control for `aisef2/app/bundle_cli.py::RELEASES` (owner authorization 2026-11-30, F5 registry batch).

A mutant of the release table is judged only by the files the registry resolves for that target — the list
`mutation._v23_kills` returns, which is what `--run-affected` runs. FINDING-F5-CLOSURE-UNDERSELECT-001:
tests/v2/test_pe8_cr8_compat.py reads the table and kills two of its mutants, and was declared for no target, so both
survived the F5 round. The control is static and reads the registry the way the runner does:

    every test module that reads the release table is in the kill set the registry resolves for the target,
    or carries a waiver naming the target it is declared for instead — and the registry must agree with the waiver.

A reader is found in the syntax tree (an attribute read of the table on the module, or a from-import of it), never
by searching text. Adding a test that reads the table without declaring it fails here; so does a waiver that the
registry no longer backs.
"""

from __future__ import annotations

import ast
import pathlib
import sys
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from validation.v2 import mutation as m  # noqa: E402

SOURCE = "aisef2/app/bundle_cli.py"
SYMBOL = "RELEASES"
TARGET = f"{SOURCE}::{SYMBOL}"
MODULE = pathlib.PurePosixPath(SOURCE).stem

#: readers of the table that are declared for another target of the same source instead: {file: (target, why)}.
#: Each line is checked against the registry below; a waiver is a visible residual, never a silent one.
WAIVED = {
    "tests/v2/test_v21_kills3_A03.py": (f"{SOURCE}::migrate", "written for migrate's release loop; declared there"),
    "tests/v2/test_v21_kills3_T03b.py": (f"{SOURCE}::migrate", "written for migrate's release loop; declared there"),
}


def _reads_the_table(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr == SYMBOL:
            base = node.value
            if (isinstance(base, ast.Name) and base.id == MODULE) or \
                    (isinstance(base, ast.Attribute) and base.attr == MODULE):
                return True
        if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[-1] == MODULE and \
                any(a.name == SYMBOL for a in node.names):
            return True
    return False


def readers() -> list[str]:
    """Every test module under tests/ whose code reads the release table, as repository-relative posix paths."""
    found = []
    for path in sorted((ROOT / "tests").rglob("*.py")):
        if _reads_the_table(ast.parse(path.read_text(encoding="utf-8"), filename=str(path))):
            found.append(path.relative_to(ROOT).as_posix())
    return found


def undeclared() -> list[str]:
    """The readers the registry neither runs for the target nor waives."""
    kills = m._v23_kills(TARGET) or []
    return [f for f in readers() if f not in kills and f not in WAIVED]


class Identity(unittest.TestCase):
    def test_the_target_is_registered_and_names_a_table_the_generator_mutates(self):
        self.assertIn(TARGET, m.TARGETS)
        source = (ROOT / SOURCE).read_text(encoding="utf-8")
        assigned = [n for n in ast.parse(source).body
                    if isinstance(n, (ast.Assign, ast.AnnAssign))
                    and any(isinstance(t, ast.Name) and t.id == SYMBOL
                            for t in (n.targets if isinstance(n, ast.Assign) else [n.target]))]
        self.assertEqual(len(assigned), 1, f"{SOURCE} binds {SYMBOL} at module level exactly once")
        self.assertGreater(len(m.mutants(source, SYMBOL, m._enum_members(source, ROOT))), 0)

    def test_the_resolved_kill_set_is_the_declared_one_then_the_growth_and_every_file_is_a_test(self):
        kills = m._v23_kills(TARGET)
        declared = list(m.TARGETS[TARGET])
        self.assertEqual(kills[:len(declared)], declared, "the declared set stays first, in its own order")
        self.assertEqual(len(kills), len(set(kills)), "no file twice")
        for rel in kills:
            path = ROOT / rel
            self.assertTrue(path.is_file(), f"{rel}: not a file")
            self.assertTrue(rel.startswith("tests/"), rel)
            self.assertNotIn(rel, m.NOT_KILL_FILES)
            cases = [c for c in ast.parse(path.read_text(encoding="utf-8")).body if isinstance(c, ast.ClassDef)
                     and any(isinstance(f, ast.FunctionDef) and f.name.startswith("test_") for f in c.body)]
            self.assertTrue(cases, f"{rel}: no test case — it could never say NO")


class Closure(unittest.TestCase):
    def test_every_reader_of_the_release_table_is_run_for_it_or_waived(self):
        self.assertTrue(readers(), "the scan finds no reader at all: it is blind, not clean")
        self.assertEqual(undeclared(), [], f"read {MODULE}.{SYMBOL} but are not in the kill set the registry resolves "
                                           f"for {TARGET} (declare them in V23_KILL_APPEND, or waive them here)")

    def test_a_waiver_holds_only_while_the_registry_backs_it(self):
        kills, found = m._v23_kills(TARGET), readers()
        for rel, (target, _why) in WAIVED.items():
            self.assertIn(rel, found, f"{rel}: waived but no longer reads the table — drop the waiver")
            self.assertNotIn(rel, kills, f"{rel}: waived but already run for {TARGET} — drop the waiver")
            self.assertIn(rel, m._v23_kills(target) or [], f"{rel}: waived as declared for {target}, which does not run it")

    def test_the_control_says_no_when_the_growth_is_gone(self):
        """The state the finding was found in: with no round-v2.3 growth the registry resolves the declared set
        alone, and the control must then name the reader that set never held."""
        with mock.patch.object(m, "V23_KILL_APPEND", {}):
            self.assertEqual(m._v23_kills(TARGET), list(m.TARGETS[TARGET]))
            self.assertEqual(undeclared(), ["tests/v2/test_pe8_cr8_compat.py"])


class Growth(unittest.TestCase):
    def test_growth_appends_to_a_registered_target_and_rewrites_no_declared_set(self):
        for target, files in m.V23_KILL_APPEND.items():
            self.assertIn(target, m.TARGETS, f"{target}: growth for a target the registry does not hold")
            for rel in files:
                self.assertTrue((ROOT / rel).is_file(), f"{target}: {rel} is not a file")
        for target, declared in m.TARGETS.items():
            kills = m._v23_kills(target)
            self.assertEqual(kills[:len(declared)], list(declared), target)
            if target not in m.V23_KILL_APPEND:
                self.assertEqual(kills, list(declared), f"{target}: resolved set differs with no growth declared")


if __name__ == "__main__":
    unittest.main()
