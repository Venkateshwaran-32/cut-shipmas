"""Tests for tools/scrub.py. Flagged strings are assembled at run time so this file stays clean."""
import importlib.util
import io
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

from eval.datasets import REPO_ROOT
from eval.tests.fakes import make_jpeg, make_png

_SPEC = importlib.util.spec_from_file_location("scrub", os.path.join(REPO_ROOT, "tools", "scrub.py"))
scrub = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(scrub)

USERS = "/" + "Users/"
HOME = USERS + "someone/project"
PRONOUN = "h" + "is plate"
SECRET_WORD = "zebra" + "crossing"


class ScrubTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, "repo")
        os.makedirs(self.root)
        self.private = os.path.join(self.tmp.name, "private.txt")
        with open(self.private, "w", encoding="utf-8") as fh:
            fh.write("# comment\n%s\nre:qu+x\nC++\n" % SECRET_WORD)
        self.addCleanup(self.restore_env, os.environ.get(scrub.PRIVATE_ENV))

    @staticmethod
    def restore_env(value):
        if value is None:
            os.environ.pop(scrub.PRIVATE_ENV, None)
        else:
            os.environ[scrub.PRIVATE_ENV] = value

    def put(self, rel, data):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(data if isinstance(data, bytes) else data.encode("utf-8"))

    def run_scrub(self, *extra, private=True):
        if private:
            os.environ[scrub.PRIVATE_ENV] = self.private
        else:
            os.environ.pop(scrub.PRIVATE_ENV, None)
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = scrub.main([self.root] + list(extra))
        return code, out.getvalue(), err.getvalue()


class TextTest(ScrubTestCase):
    def test_clean_tree_passes(self):
        self.put("README.md", "A photo of a meal goes in; a calorie range comes out.\n")
        self.put("examples/01.png", make_png(2, 2, (1, 2, 3)))
        code, out, _ = self.run_scrub()
        self.assertEqual(code, 0)
        self.assertIn("total: 0 hit(s)", out)

    def test_generic_patterns_hit_with_line_numbers(self):
        self.put("docs/a.md", "fine\npath %s here\n%s\n" % (HOME, PRONOUN))
        code, out, _ = self.run_scrub()
        self.assertEqual(code, 1)
        self.assertIn("docs/a.md: 2 hit(s)", out)
        self.assertIn("line 2: pattern '%s'" % USERS, out)
        self.assertIn("line 3: pattern", out)

    def test_private_strings_reported_by_number_only(self):
        self.put("src/x.py", "x = '%s'\ny = 'quuux'\nlang = 'C++ and C'\n" % SECRET_WORD.upper())
        code, out, _ = self.run_scrub()
        self.assertEqual(code, 1)
        self.assertIn("line 1: private string #1", out)
        self.assertIn("line 2: private string #2", out)
        self.assertIn("line 3: private string #3", out)
        self.assertNotIn(SECRET_WORD, out.lower())

    def test_private_strings_match_whole_words(self):
        self.put("a.txt", "%sx\n" % SECRET_WORD)
        self.assertEqual(self.run_scrub()[0], 0)

    def test_unset_env_warns_and_require_private_fails(self):
        self.put("a.txt", "%s\n" % SECRET_WORD)
        code, _, err = self.run_scrub(private=False)
        self.assertEqual(code, 0)
        self.assertIn("NOT checked", err)
        self.assertEqual(self.run_scrub("--require-private", private=False)[0], 2)
        os.environ[scrub.PRIVATE_ENV] = os.path.join(self.tmp.name, "missing.txt")
        with redirect_stderr(io.StringIO()):
            self.assertEqual(scrub.main([self.root]), 2)

    def test_patterns_file_is_exempt_from_pattern_scan_only(self):
        patterns = os.path.join(self.root, "tools", "scrub_patterns.txt")
        self.put("tools/scrub_patterns.txt", "%s\n# %s\n" % (USERS, SECRET_WORD))
        code, out, _ = self.run_scrub("--patterns", patterns)
        self.assertEqual(code, 1)
        self.assertIn("tools/scrub_patterns.txt: 1 hit(s)", out)
        self.assertIn("private string #1", out)


class FileTest(ScrubTestCase):
    def test_private_files_flagged(self):
        for rel in (".env", "eval/cache/fixture/m/k.json", "eval/results/r/per_plate.jsonl", "data/n5k/x.csv",
                    "notes/meals.csv", ".DS_Store", "src/__pycache__/a.pyc", "id_rsa"):
            self.put(rel, "x\n")
        self.put(".env.example", "API_KEY_NAME=\n")
        self.put("eval/fixtures/own/meals.csv", "meal_id\n")
        code, out, _ = self.run_scrub()
        self.assertEqual(code, 1)
        for rel in (".env:", "k.json:", "per_plate.jsonl:", "data/n5k/x.csv:", "notes/meals.csv:", ".DS_Store:",
                    "a.pyc:", "id_rsa:"):
            self.assertIn(rel, out)
        self.assertNotIn(".env.example:", out)
        self.assertNotIn("eval/fixtures/own/meals.csv:", out)

    def test_gitignore_excludes_files_from_the_publishable_set(self):
        self.put(".gitignore", "# local\n.env\neval/cache/\n*.pyc\n/data\n")
        self.put(".env", "x\n")
        self.put("eval/cache/k.json", "%s\n" % HOME)
        self.put("src/a.pyc", "x\n")
        self.put("data/n.csv", "x\n")
        self.put("docs/data/keep.md", "x\n")
        files, how = scrub.publishable_files(self.root)
        self.assertEqual(how, "walk with root .gitignore")
        self.assertEqual(files, [".gitignore", "docs/data/keep.md"])

    def test_gitignore_negation_and_anchors(self):
        rules = [(False, "*.log", False, False), (True, "keep.log", False, False), (False, "build", True, False)]
        self.assertTrue(scrub.is_ignored("a/b.log", False, rules))
        self.assertFalse(scrub.is_ignored("a/keep.log", False, rules))
        self.assertTrue(scrub.is_ignored("x/build", True, rules))
        self.assertFalse(scrub.is_ignored("x/build", False, rules))


class ImageTest(ScrubTestCase):
    def test_png_text_chunk_flagged(self):
        self.put("examples/01.png", make_png(2, 2, (9, 9, 9), text="camera note"))
        code, out, _ = self.run_scrub()
        self.assertEqual(code, 1)
        self.assertIn("image metadata: PNG tEXt chunk", out)

    def test_jpeg_app1_flagged_and_clean_jpeg_passes(self):
        self.put("examples/a.jpg", make_jpeg(app1=True))
        self.put("examples/b.jpeg", make_jpeg(app1=False))
        code, out, _ = self.run_scrub()
        self.assertEqual(code, 1)
        self.assertIn("examples/a.jpg: 1 hit(s)", out)
        self.assertIn("APP1", out)
        self.assertNotIn("examples/b.jpeg:", out)

    def test_unverifiable_and_broken_images(self):
        self.put("examples/c.heic", b"\x00\x00\x00\x18ftypheic")
        self.put("examples/d.png", b"not a png")
        code, out, _ = self.run_scrub()
        self.assertEqual(code, 1)
        self.assertIn("cannot be checked", out)
        self.assertIn("not a valid PNG", out)

    def test_webp_exif_chunk(self):
        chunk = b"EXIF" + (4).to_bytes(4, "little") + b"abcd"
        data = b"RIFF" + (4 + len(chunk)).to_bytes(4, "little") + b"WEBP" + chunk
        self.assertEqual(scrub.webp_metadata(data), ["WebP EXIF chunk"])

    def test_repo_fixture_images_are_clean(self):
        for folder in ("eval/fixtures",):
            for base, _, files in os.walk(os.path.join(REPO_ROOT, folder)):
                for name in files:
                    if name.endswith(".png"):
                        with open(os.path.join(base, name), "rb") as fh:
                            self.assertEqual(scrub.png_metadata(fh.read()), [], name)


if __name__ == "__main__":
    unittest.main()
