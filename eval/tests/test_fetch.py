"""Tests for eval/fetch_n5k.py against the stubbed bucket listing; no network is used."""
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

from eval import datasets, fetch_n5k
from eval.tests.fakes import StubTransport

FIX = datasets.FIXTURE_N5K_DIR


def pages():
    with open(os.path.join(FIX, "listing.json"), encoding="utf-8") as fh:
        return json.load(fh)


def run_main(argv, transport):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = fetch_n5k.main(argv, transport=transport)
    return code, out.getvalue(), err.getvalue()


class ListingTest(unittest.TestCase):
    def test_pagination_and_rgb_filter(self):
        stub = StubTransport(FIX, pages())
        items = fetch_n5k.fetch_listing(stub)
        self.assertEqual(len(stub.urls), 2)
        self.assertIn("pageToken=page-2", stub.urls[1])
        self.assertTrue(all(u.startswith(fetch_n5k.LISTING_URL + "?prefix=") for u in stub.urls))
        images = fetch_n5k.images_from_items(items)
        self.assertEqual(len(images), 13)
        self.assertEqual(images["dish_1561000000"][0], 74)

    def test_listing_never_loops_forever(self):
        loop = [{"items": [], "nextPageToken": "same"}, {"items": [], "nextPageToken": "same"}]
        with self.assertRaises(fetch_n5k.FetchError):
            fetch_n5k.fetch_listing(StubTransport(FIX, loop))

    def test_saved_listing_formats(self):
        flat = [item for page in pages() for item in page["items"]]
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "flat.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(flat, fh)
            self.assertEqual(fetch_n5k.load_listing(path), flat)
        self.assertEqual(fetch_n5k.load_listing(os.path.join(FIX, "listing.json")), flat)

    def test_md5_matches_bucket_format(self):
        path = os.path.join(FIX, datasets.IMAGE_PATH.format(dish_id="dish_1561000000"))
        self.assertEqual(fetch_n5k.md5_b64(path), "OpzbaiACzHFvN0cfMmO5DQ==")


class SampleCommandTest(unittest.TestCase):
    def test_sample_from_bucket_listing_writes_manifests(self):
        stub = StubTransport(FIX, pages())
        with tempfile.TemporaryDirectory() as tmp:
            code, out, _ = run_main(["--data-dir", FIX, "--manifest-dir", tmp, "sample"], stub)
            self.assertEqual(code, 0)
            self.assertEqual(datasets.read_manifest(os.path.join(tmp, "n5k_test.csv")),
                             datasets.read_manifest(os.path.join(FIX, "manifests", "n5k_test.csv")))
            with open(os.path.join(tmp, fetch_n5k.EXCLUSIONS_FILE), encoding="utf-8") as fh:
                self.assertEqual(len(fh.read().strip().splitlines()), 5)
        self.assertIn("total image bytes: 518", out)
        self.assertIn("excluded dish_1561000800 (test): more than 9.5 kcal per gram", out)
        self.assertTrue(all("pageToken" in u or "prefix=" in u for u in stub.urls))

    def test_dry_run_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out, _ = run_main(["--data-dir", FIX, "--manifest-dir", tmp, "sample", "--dry-run",
                                     "--listing", os.path.join(FIX, "listing.json")], StubTransport(FIX))
            self.assertEqual((code, os.listdir(tmp)), (0, []))
        self.assertIn("dry run", out)

    def test_fallback_dev_from_test_split_by_group(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_main(["--data-dir", FIX, "--manifest-dir", tmp, "sample", "--n-test", "3", "--n-dev", "1",
                      "--dev-from", "test", "--listing", os.path.join(FIX, "listing.json")], StubTransport(FIX))
            test = datasets.read_manifest(os.path.join(tmp, "n5k_test.csv"))
            dev = datasets.read_manifest(os.path.join(tmp, "n5k_dev.csv"))
        self.assertEqual((len(test), len(dev)), (3, 1))
        self.assertFalse({r.group for r in test} & {r.group for r in dev})

    def test_save_listing(self):
        with tempfile.TemporaryDirectory() as tmp:
            saved = os.path.join(tmp, "listing.json")
            run_main(["--data-dir", FIX, "--manifest-dir", tmp, "sample", "--dry-run", "--save-listing", saved],
                     StubTransport(FIX, pages()))
            self.assertEqual(len(fetch_n5k.load_listing(saved)), 14)

    def test_sample_needs_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, _, err = run_main(["--data-dir", tmp, "sample"], StubTransport(FIX, pages()))
        self.assertEqual(code, 2)
        self.assertIn("fetch_n5k metadata", err)


class DownloadTest(unittest.TestCase):
    def test_images_download_and_verify(self):
        stub = StubTransport(FIX, base_url=fetch_n5k.BASE_URL)
        manifests = os.path.join(FIX, "manifests")
        with tempfile.TemporaryDirectory() as tmp:
            code, out, _ = run_main(["--data-dir", tmp, "--manifest-dir", manifests, "images", "--dry-run"], stub)
            self.assertEqual(code, 0)
            self.assertIn("7 of 7 images to download, 518 bytes", out)
            self.assertEqual(stub.urls, [])
            code, _, err = run_main(["--data-dir", tmp, "--manifest-dir", manifests, "images"], stub)
            self.assertEqual(code, 2)
            self.assertIn("--max-bytes of at least 518", err)
            code, out, _ = run_main(["--data-dir", tmp, "--manifest-dir", manifests, "images", "--max-bytes", "518"], stub)
            self.assertEqual(code, 0)
            self.assertEqual(len(stub.urls), 7)
            self.assertTrue(all(u.endswith("/rgb.png") for u in stub.urls))
            for split in ("test", "dev"):
                for row in datasets.read_manifest(datasets.manifest_path(split, manifests)):
                    path = os.path.join(tmp, datasets.IMAGE_PATH.format(dish_id=row.id))
                    self.assertEqual(fetch_n5k.md5_b64(path), row.md5)
            code, out, _ = run_main(["--data-dir", tmp, "--manifest-dir", manifests, "images", "--max-bytes", "0"], stub)
            self.assertEqual(code, 0)
            self.assertIn("0 of 7 images to download", out)
        self.assertFalse(any(u.endswith(".tar.gz") for u in stub.urls))

    def test_md5_mismatch_is_rejected_and_not_kept(self):
        rel = datasets.IMAGE_PATH.format(dish_id="dish_1558000000")
        stub = StubTransport(FIX, base_url=fetch_n5k.BASE_URL, overrides={rel: b"x" * 74})
        with tempfile.TemporaryDirectory() as tmp:
            code, _, err = run_main(["--data-dir", tmp, "--manifest-dir", os.path.join(FIX, "manifests"),
                                     "images", "--max-bytes", "1000"], stub)
            self.assertEqual(code, 1)
            self.assertIn("md5", err)
            dest = os.path.join(tmp, rel)
            self.assertFalse(os.path.exists(dest) or os.path.exists(dest + ".part"))

    def test_network_failure_cleans_up(self):
        stub = StubTransport(os.path.join(FIX, "nothing-here"), base_url=fetch_n5k.BASE_URL)
        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "f.png")
            with self.assertRaisesRegex(fetch_n5k.FetchError, "download failed"):
                fetch_n5k.fetch_file(stub, fetch_n5k.BASE_URL + "x.png", dest, 1, "a")
            self.assertEqual(os.listdir(tmp), [])

    def test_metadata_stage(self):
        objects = {}
        for rel in datasets.METADATA_FILES + tuple(datasets.SPLIT_FILES.values()):
            path = os.path.join(FIX, rel)
            objects[rel] = (os.path.getsize(path), fetch_n5k.md5_b64(path))
        stub = StubTransport(FIX, base_url=fetch_n5k.BASE_URL)
        args = fetch_n5k.build_parser().parse_args(["metadata"])
        with tempfile.TemporaryDirectory() as tmp:
            args.data_dir = tmp
            with redirect_stdout(io.StringIO()):
                self.assertEqual(fetch_n5k.cmd_metadata(args, stub, objects), 0)
                self.assertEqual(len(datasets.load_metadata(tmp)), 13)
                fetch_n5k.cmd_metadata(args, stub, objects)
        self.assertEqual(len(stub.urls), 4)

    def test_pinned_metadata_table(self):
        self.assertEqual(sum(size for size, _ in fetch_n5k.METADATA_OBJECTS.values()), 2437100)
        self.assertEqual(len(fetch_n5k.METADATA_OBJECTS), 7)


if __name__ == "__main__":
    unittest.main()
