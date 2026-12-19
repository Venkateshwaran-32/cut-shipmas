"""Tests for eval/datasets.py: metadata parsing, exclusions, plate groups, the draw, loaders."""
import csv
import io
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr

from eval import datasets
from eval.fetch_n5k import images_from_items, load_listing
from eval.tests.fakes import make_png

FIX = datasets.FIXTURE_N5K_DIR


def dish(dish_id, kcal=300.0, mass=250.0, ingredients=()):
    return datasets.DishRow(dish_id, kcal, mass, 10.0, 30.0, 20.0, tuple(ingredients))


class MetadataTest(unittest.TestCase):
    def test_parses_both_layouts_and_ragged_rows(self):
        meta = datasets.load_metadata(FIX)
        self.assertEqual(len(meta), 13)
        no_header = meta["dish_1561000900"]
        self.assertEqual((no_header.kcal, no_header.mass_g, no_header.fat_g, no_header.carbs_g, no_header.protein_g),
                         (455.0, 380.0, 18.2, 48.0, 24.1))
        self.assertEqual(len(no_header.ingredients), 3)
        with_header = meta["dish_1561001000"]
        self.assertEqual(with_header.kcal, 260.0)
        self.assertEqual(with_header.ingredients, (("ingr_0000000014", 120.0), ("ingr_0000000015", 20.0)))

    def test_header_detection_only_on_first_row(self):
        rows = list(csv.reader(io.StringIO("dish_1,100,90,1,2,3\ndish_2,200,150,1,2,3\n")))
        self.assertEqual(sorted(datasets.parse_metadata_rows(rows)), ["dish_1", "dish_2"])
        rows = list(csv.reader(io.StringIO("dish_id,total_calories,a,b,c,d\ndish_2,200,150,1,2,3\n")))
        self.assertEqual(list(datasets.parse_metadata_rows(rows)), ["dish_2"])

    def test_bad_rows_raise_with_row_number(self):
        with self.assertRaisesRegex(ValueError, "row 2: expected at least 6"):
            datasets.parse_metadata_rows([["dish_1", "1", "2", "3", "4", "5"], ["dish_2", "1"]])
        with self.assertRaisesRegex(ValueError, "row 1: a total is not a number"):
            datasets.parse_metadata_rows([["dish_1", "1", "x", "3", "4", "5"]])
        with self.assertRaisesRegex(ValueError, "twice"):
            datasets.parse_metadata_rows([["dish_1", "1", "2", "3", "4", "5"], ["dish_1", "9", "2", "3", "4", "5"]])

    def test_split_ids(self):
        ids = datasets.read_ids(os.path.join(FIX, datasets.SPLIT_FILES["test"]))
        self.assertEqual(len(ids), 10)
        self.assertTrue(all(i.startswith("dish_") for i in ids))


class SamplingTest(unittest.TestCase):
    def test_exclusion_reasons(self):
        meta = {"a": dish("a", mass=9.9), "b": dish("b", kcal=9.0), "c": dish("c", kcal=960, mass=100), "d": dish("d")}
        self.assertEqual(datasets.exclusion_reason("zz", meta), "no metadata row")
        self.assertIn("total_mass", datasets.exclusion_reason("a", meta))
        self.assertIn("total_calories", datasets.exclusion_reason("b", meta))
        self.assertIn("kcal per gram", datasets.exclusion_reason("c", meta))
        self.assertIsNone(datasets.exclusion_reason("d", meta))

    def test_incremental_scans_group_and_keep_latest(self):
        meta = {
            "dish_0100": dish("dish_0100", ingredients=[("i1", 100.0)]),
            "dish_0160": dish("dish_0160", ingredients=[("i1", 100.0), ("i2", 85.0)]),
            "dish_0200": dish("dish_0200", ingredients=[("i1", 100.0), ("i2", 85.0), ("i3", 10.0)]),
            "dish_0300": dish("dish_0300", ingredients=[("i1", 120.0)]),
            "dish_0050": dish("dish_0050", ingredients=[("i9", 5.0)]),
        }
        groups = datasets.group_scans(meta, meta)
        self.assertEqual(groups["dish_0160"], "dish_0100")
        self.assertEqual(groups["dish_0200"], "dish_0100")
        self.assertEqual(groups["dish_0300"], "dish_0300")
        self.assertEqual(groups["dish_0050"], "dish_0050")
        self.assertEqual(datasets.representatives(groups)["dish_0100"], "dish_0200")
        self.assertEqual(datasets.group_size_histogram(groups), {1: 2, 3: 1})

    def test_empty_ingredient_set_never_starts_a_chain(self):
        meta = {"dish_1": dish("dish_1"), "dish_2": dish("dish_2", ingredients=[("i1", 1.0)])}
        self.assertEqual(datasets.group_scans(meta, meta), {"dish_1": "dish_1", "dish_2": "dish_2"})

    def test_draw_order_is_salted_hash_order(self):
        import hashlib
        groups = ["g%d" % i for i in range(20)]
        expected = sorted(groups, key=lambda g: hashlib.sha256(("20261217:" + g).encode()).hexdigest())
        self.assertEqual(datasets.draw_order(groups), expected)
        self.assertNotEqual(datasets.draw_order(groups, salt="other"), expected)

    def test_fixture_sample_matches_committed_manifests(self):
        meta = datasets.load_metadata(FIX)
        available = images_from_items(load_listing(os.path.join(FIX, "listing.json")))
        test_ids = datasets.read_ids(os.path.join(FIX, datasets.SPLIT_FILES["test"]))
        sample = datasets.build_sample(test_ids, meta, available, 150)
        self.assertEqual(sample.pool_size, 9)
        self.assertEqual(len(sample.exclusions), 4)
        self.assertEqual(sample.histogram, {1: 3, 2: 1})
        committed = datasets.read_manifest(os.path.join(FIX, "manifests", "n5k_test.csv"))
        self.assertEqual(sample.rows, committed)
        self.assertIn(("dish_1561000160", "dish_1561000100"), [(r.id, r.group) for r in committed])
        smaller = datasets.build_sample(test_ids, meta, available, 2)
        self.assertEqual(smaller.rows, committed[:2])

    def test_manifest_round_trip(self):
        rows = [datasets.ManifestRow("dish_1", "dish_1", 10, "abc=="), datasets.ManifestRow("dish_3", "dish_2", 5, "x")]
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "m", "n5k_dev.csv")
            datasets.write_manifest(path, rows)
            self.assertEqual(datasets.read_manifest(path), rows)


class LoaderTest(unittest.TestCase):
    def test_fixture_plates(self):
        plates = datasets.load_plates("fixture", "test")
        self.assertEqual([p.plate_id for p in plates][0], "dish_1561000000")
        self.assertEqual(len(plates), 4)
        first = plates[0]
        self.assertEqual((first.kcal, first.protein_g, first.carbs_g, first.fat_g), (312.5, 20.4, 30.2, 12.1))
        self.assertTrue(first.read_photos()[0].startswith(b"\x89PNG"))
        self.assertEqual(len(datasets.load_plates("fixture", "dev")), 3)

    def test_train_mean(self):
        self.assertAlmostEqual(datasets.baseline_mean("fixture"), (380 + 205 + 540 + 150) / 4.0)
        self.assertIsNone(datasets.baseline_mean("own"))

    def test_missing_images_are_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copytree(os.path.join(FIX, "metadata"), os.path.join(tmp, "metadata"))
            with self.assertRaisesRegex(FileNotFoundError, "4 sampled images are missing"):
                datasets.load_n5k(tmp, "test", os.path.join(FIX, "manifests"))
            with self.assertRaisesRegex(FileNotFoundError, "no manifest"):
                datasets.load_n5k(tmp, "test", tmp)

    def test_unknown_dataset(self):
        with self.assertRaises(ValueError):
            datasets.load_plates("nope", "dev")


class OwnMealsTest(unittest.TestCase):
    def write(self, tmp, body, photos=("a.png",)):
        os.makedirs(os.path.join(tmp, "photos"), exist_ok=True)
        for name in photos:
            with open(os.path.join(tmp, "photos", name), "wb") as fh:
                fh.write(make_png(2, 2, (1, 2, 3)))
        with open(os.path.join(tmp, "meals.csv"), "w", encoding="utf-8") as fh:
            fh.write(body)

    def test_fixture_rows(self):
        plates = {p.plate_id: p for p in datasets.load_own_meals(datasets.FIXTURE_OWN_DIR)}
        self.assertEqual(len(plates), 3)
        two = plates["own-002"]
        self.assertEqual((two.kcal, two.protein_g, two.fat_g), (480.0, 24.0, 18.0))
        self.assertEqual(len(two.photos), 2)
        self.assertTrue(two.label_visible)
        three = plates["own-003"]
        self.assertEqual((three.kcal, three.protein_g, three.label_visible), (180.0, None, False))
        self.assertEqual(three.split, datasets.own_split("own-003"))
        self.assertEqual(plates["own-001"].note, "granola bar")
        for plate in plates.values():
            for path in plate.photos:
                self.assertTrue(path.startswith(os.path.join(datasets.FIXTURE_OWN_DIR, "photos")))

    def test_split_filter(self):
        plates = datasets.load_plates("own", "test", own_dir=datasets.FIXTURE_OWN_DIR)
        self.assertTrue({"own-001", "own-002"} <= {p.plate_id for p in plates})

    def test_missing_folder_gives_empty_list_and_message(self):
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(datasets.load_own_meals(None), [])
            self.assertEqual(datasets.load_own_meals("/nonexistent-folder-for-test"), [])
        self.assertIn("0 meals loaded", err.getvalue())

    def test_errors_are_row_numbered(self):
        header = "meal_id,photos,kcal_label,label_basis,portion_fraction,label_visible_in_photo,split\n"
        body = header + (
            "m1,a.png,250,whole_pack,,false,test\n"
            "m2,a.png,,whole_pack,,false,test\n"
            "m3,missing.png,100,per_serving,,maybe,dev\n"
            "m4,a.png,abc,by_eye,0,,test\n"
            "m1,a.png,100,whole_pack,,,dev\n"
            "m5,../a.png,100,whole_pack,,,later\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            self.write(tmp, body)
            with self.assertRaises(ValueError) as ctx:
                datasets.load_own_meals(tmp)
        message = str(ctx.exception)
        self.assertIn("row 3: kcal_label is required", message)
        self.assertIn("row 4: photo 'missing.png' not found", message)
        self.assertIn("row 4: label_visible_in_photo", message)
        self.assertIn("row 5: kcal_label is not a number", message)
        self.assertIn("row 5: label_basis must be one of", message)
        self.assertIn("row 5: portion_fraction", message)
        self.assertIn("row 6: duplicate meal_id", message)
        self.assertIn("row 7: photo '../a.png' must be a file name", message)
        self.assertIn("row 7: split must be dev or test", message)
        self.assertNotIn("row 2", message)

    def test_missing_required_column(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.write(tmp, "meal_id,photos,kcal_label\nm1,a.png,100\n")
            with self.assertRaisesRegex(ValueError, "missing required columns: label_basis"):
                datasets.load_own_meals(tmp)


if __name__ == "__main__":
    unittest.main()
