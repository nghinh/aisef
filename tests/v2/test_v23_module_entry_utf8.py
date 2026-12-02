"""`python -m aisef2.app.bundle_cli` writes UTF-8 whatever the console's code page says (S070, 2026-12-01).

The module entry used to write in the console's code page. `approve -h` holds U+2014, so an ascii stdout (cp437 and
cp932 too) died with UnicodeEncodeError, exit 1, and a cp1252 one wrote byte 0x97, which a UTF-8 reader rejects. A
refusal naming a non-ASCII path reached stderr as backslash escapes. The shipped entry (`aisef bundle`, through
aisef/cli/parser.py `_speak_utf8`) never did either.

Each help page is compared with the same page rendered in-process (main() on a StringIO) and encoded as UTF-8. The test
pins the encoding of whatever the parser says, never its wording."""

from __future__ import annotations

import contextlib
import io
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from aisef2.app import bundle_cli  # noqa: E402

PAGES = ([], ["init"], ["seal"], ["approve"], ["lint"], ["explain"], ["continue"], ["migrate"])
CODECS = ("ascii", "cp1252")        # one cannot encode U+2014 at all; the other encodes it as a non-UTF-8 byte
FIXED = {"COLUMNS": "80", "PYTHON_COLORS": "0"}     # the same wrapping and no colour, in-process and in the child


def entry(codec: str, *argv: str, module: str = "aisef2.app.bundle_cli") -> tuple[int, bytes, bytes]:
    """(exit status, stdout, stderr) of `python -m MODULE ARGV` on a `codec` stdout and stderr."""
    env = {**os.environ, **FIXED, "PYTHONIOENCODING": codec,
           "PYTHONPATH": os.pathsep.join(p for p in (str(ROOT), os.environ.get("PYTHONPATH")) if p)}
    r = subprocess.run([sys.executable, "-m", module, *argv], cwd=ROOT, env=env, capture_output=True, timeout=120)
    return r.returncode, r.stdout.replace(b"\r\n", b"\n"), r.stderr.replace(b"\r\n", b"\n")


def rendered(*argv: str, main=bundle_cli.main) -> str:
    """What MAIN prints for ARGV, as text (no encoding involved)."""
    out = io.StringIO()
    with mock.patch.dict(os.environ, FIXED), contextlib.redirect_stdout(out), contextlib.suppress(SystemExit):
        main(list(argv))
    return out.getvalue()


class ModuleEntryOnANonUtf8Console(unittest.TestCase):
    def test_every_help_page_is_its_text_in_utf8(self) -> None:
        for codec in CODECS:
            for page in PAGES:
                with self.subTest(codec=codec, page=page):
                    code, out, err = entry(codec, *page, "-h")
                    self.assertEqual((code, err.decode("utf-8", "replace")), (0, ""))
                    self.assertEqual(out, rendered(*page, "-h").encode("utf-8"))

    def test_a_refusal_names_a_non_ascii_path_in_utf8(self) -> None:
        with tempfile.TemporaryDirectory() as t:
            path = str(pathlib.Path(t) / "bündle—x.json")      # never created: _read refuses it by name
            for codec in CODECS:
                with self.subTest(codec=codec):
                    code, out, err = entry(codec, "lint", path)
                    self.assertEqual((code, out), (2, b""))
                    self.assertIn(path, err.decode("utf-8", "replace"))

    def test_the_run_help_is_its_text_in_utf8(self) -> None:
        """`python -m aisef2.app.cli -h`: its --anchor-out help holds U+2014 as well. (`python -m aisef2.app.demo`
        gets the same entry fix but is not run here: it would run the whole demo.)"""
        from aisef2.app import cli
        for codec in CODECS:
            with self.subTest(codec=codec):
                code, out, err = entry(codec, "-h", module="aisef2.app.cli")
                self.assertEqual((code, err.decode("utf-8", "replace")), (0, ""))
                self.assertEqual(out, rendered("-h", main=cli.run).encode("utf-8"))


if __name__ == "__main__":
    unittest.main()
