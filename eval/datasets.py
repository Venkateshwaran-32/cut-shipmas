"""Dataset loaders and the Nutrition5k sampling rules.

Every loader returns a list of ``Plate``. A plate holds photo *paths* and its truth
values; photo bytes are read only when the runner sends them, and are never copied.

Nutrition5k layout (as published, mirrored by ``eval/fixtures/n5k``)::

    metadata/dish_metadata_cafe1.csv          ragged rows, header row optional
    metadata/dish_metadata_cafe2.csv
    dish_ids/splits/rgb_test_ids.txt          one dish id per line
    dish_ids/splits/rgb_train_ids.txt
    imagery/realsense_overhead/<dish id>/rgb.png

Only the first six metadata fields are read as truth: dish id, total calories,
total mass, total fat, total carbs, total protein. Ingredient blocks (an ``ingr_``
id followed by name and grams) are read only to group repeat scans of one plate.
"""
from __future__ import annotations

import csv
import hashlib
import os
import re
import sys
from dataclasses import dataclass
from typing import Dict, FrozenSet, Iterable, List, NamedTuple, Optional, Sequence, Tuple

EVAL_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(EVAL_DIR)
MANIFEST_DIR = os.path.join(EVAL_DIR, "manifests")
FIXTURE_N5K_DIR = os.path.join(EVAL_DIR, "fixtures", "n5k")
FIXTURE_OWN_DIR = os.path.join(EVAL_DIR, "fixtures", "own")
DEFAULT_N5K_DIR = os.path.join(REPO_ROOT, "data", "n5k")

SAMPLE_SALT = "20261217"
METADATA_FILES = ("metadata/dish_metadata_cafe1.csv", "metadata/dish_metadata_cafe2.csv")
SPLIT_FILES = {"test": "dish_ids/splits/rgb_test_ids.txt", "dev": "dish_ids/splits/rgb_train_ids.txt"}
IMAGE_PATH = "imagery/realsense_overhead/{dish_id}/rgb.png"
MANIFEST_FIELDS = ("id", "group", "bytes", "md5")

MIN_MASS_G = 10.0
MIN_KCAL = 10.0
MAX_KCAL_PER_G = 9.5

OWN_REQUIRED = ("meal_id", "photos", "kcal_label", "label_basis")
LABEL_BASES = ("whole_pack", "per_serving", "per_100g_weighed")
SPLITS = ("dev", "test")

_INGREDIENT_ID = re.compile(r"^ingr_\d+$")
_TRUE = {"true", "yes", "y", "1"}
_FALSE = {"false", "no", "n", "0", ""}


@dataclass(frozen=True)
class Plate:
    """One scored meal: photo paths plus truth values.

    ``note`` is sent to the model as the user's note, exactly as the app would;
    it must never carry the truth. ``label_visible`` is set for own meals only.
    """

    plate_id: str
    photos: Tuple[str, ...]
    kcal: float
    protein_g: Optional[float] = None
    carbs_g: Optional[float] = None
    fat_g: Optional[float] = None
    split: str = "test"
    group: str = ""
    note: str = ""
    label_visible: Optional[bool] = None
    source: str = "n5k"

    def read_photos(self) -> List[bytes]:
        """Return the photo bytes in order (the paths themselves are never sent)."""
        out = []
        for path in self.photos:
            with open(path, "rb") as fh:
                out.append(fh.read())
        return out


@dataclass(frozen=True)
class DishRow:
    """Dish-level truth from a Nutrition5k metadata row."""

    dish_id: str
    kcal: float
    mass_g: float
    fat_g: float
    carbs_g: float
    protein_g: float
    ingredients: Tuple[Tuple[str, float], ...] = ()


class ManifestRow(NamedTuple):
    """One sampled dish: id, plate group, image size in bytes, image md5 (base64)."""

    id: str
    group: str
    bytes: int
    md5: str


@dataclass
class Sample:
    """Result of drawing a sample from one split."""

    rows: List[ManifestRow]
    exclusions: List[Tuple[str, str]]
    histogram: Dict[int, int]
    pool_size: int
    n_groups: int


# --- Nutrition5k metadata -------------------------------------------------------


def _is_number(text: str) -> bool:
    try:
        float(text)
    except (TypeError, ValueError):
        return False
    return True


def parse_metadata_rows(rows: Iterable[Sequence[str]], source: str = "metadata") -> Dict[str, DishRow]:
    """Parse ragged metadata rows. A first row whose second field is not numeric is a header."""
    out: Dict[str, DishRow] = {}
    for line_no, row in enumerate(rows, 1):
        if not row or not row[0].strip():
            continue
        if line_no == 1 and (len(row) < 2 or not _is_number(row[1])):
            continue
        if len(row) < 6:
            raise ValueError("%s row %d: expected at least 6 fields, got %d" % (source, line_no, len(row)))
        try:
            kcal, mass, fat, carbs, protein = (float(x) for x in row[1:6])
        except ValueError:
            raise ValueError("%s row %d: a total is not a number" % (source, line_no)) from None
        ingredients = []
        for i in range(6, len(row) - 2):
            if _INGREDIENT_ID.match(row[i].strip()) and _is_number(row[i + 2]):
                ingredients.append((row[i].strip(), float(row[i + 2])))
        dish = DishRow(row[0].strip(), kcal, mass, fat, carbs, protein, tuple(ingredients))
        previous = out.get(dish.dish_id)
        if previous is not None and previous != dish:
            raise ValueError("%s row %d: %s appears twice with different values" % (source, line_no, dish.dish_id))
        out[dish.dish_id] = dish
    return out


def load_metadata(data_dir: str) -> Dict[str, DishRow]:
    """Read both cafeteria metadata files under ``data_dir``."""
    merged: Dict[str, DishRow] = {}
    for rel in METADATA_FILES:
        path = os.path.join(data_dir, rel)
        if not os.path.exists(path):
            raise FileNotFoundError("missing %s: run `python -m eval.fetch_n5k metadata` first" % rel)
        with open(path, newline="", encoding="utf-8") as fh:
            rows = parse_metadata_rows(csv.reader(fh), source=rel)
        for dish_id, dish in rows.items():
            if dish_id in merged and merged[dish_id] != dish:
                raise ValueError("%s appears in two metadata files with different values" % dish_id)
            merged[dish_id] = dish
    return merged


def read_ids(path: str) -> List[str]:
    """Read a split file: one dish id per line, blanks ignored."""
    with open(path, encoding="utf-8") as fh:
        return [line.strip() for line in fh if line.strip()]


def exclusion_reason(dish_id: str, meta: Dict[str, DishRow]) -> Optional[str]:
    """Return why a dish is excluded from sampling, or None if it is kept."""
    dish = meta.get(dish_id)
    if dish is None:
        return "no metadata row"
    if dish.mass_g < MIN_MASS_G:
        return "total_mass below %g g" % MIN_MASS_G
    if dish.kcal < MIN_KCAL:
        return "total_calories below %g" % MIN_KCAL
    if dish.kcal / dish.mass_g > MAX_KCAL_PER_G:
        return "more than %g kcal per gram" % MAX_KCAL_PER_G
    return None


# --- Plate groups and the draw --------------------------------------------------


def _timestamp(dish_id: str) -> Tuple[int, str]:
    digits = re.search(r"\d+", dish_id)
    return (int(digits.group()) if digits else 0, dish_id)


def _ingredient_set(dish: DishRow) -> FrozenSet[Tuple[str, float]]:
    return frozenset((ingr, round(grams, 1)) for ingr, grams in dish.ingredients)


def group_scans(ids: Iterable[str], meta: Dict[str, DishRow]) -> Dict[str, str]:
    """Map each dish id to its plate group.

    Incremental scans of one plate are stored as separate dishes. Walking the ids in
    time order, a dish joins the previous dish's group when its (ingredient id, grams)
    set contains the previous dish's non-empty set. The group id is the earliest member.
    """
    groups: Dict[str, str] = {}
    prev_id: Optional[str] = None
    prev_set: FrozenSet[Tuple[str, float]] = frozenset()
    for dish_id in sorted(ids, key=_timestamp):
        current = _ingredient_set(meta[dish_id])
        if prev_id is not None and prev_set and prev_set <= current:
            groups[dish_id] = groups[prev_id]
        else:
            groups[dish_id] = dish_id
        prev_id, prev_set = dish_id, current
    return groups


def representatives(groups: Dict[str, str]) -> Dict[str, str]:
    """Pick one scan per group: the latest, which is the most complete plate."""
    chosen: Dict[str, str] = {}
    for dish_id, group in groups.items():
        if group not in chosen or _timestamp(dish_id) > _timestamp(chosen[group]):
            chosen[group] = dish_id
    return chosen


def group_size_histogram(groups: Dict[str, str]) -> Dict[int, int]:
    """Return {group size: number of groups of that size}."""
    sizes: Dict[str, int] = {}
    for group in groups.values():
        sizes[group] = sizes.get(group, 0) + 1
    hist: Dict[int, int] = {}
    for size in sizes.values():
        hist[size] = hist.get(size, 0) + 1
    return dict(sorted(hist.items()))


def draw_order(group_ids: Iterable[str], salt: str = SAMPLE_SALT) -> List[str]:
    """Order group ids by sha256("<salt>:<group id>"), the fixed sampling order."""
    return sorted(group_ids, key=lambda g: hashlib.sha256(("%s:%s" % (salt, g)).encode("utf-8")).hexdigest())


def build_sample(
    split_ids: Sequence[str],
    meta: Dict[str, DishRow],
    available: Dict[str, Tuple[int, str]],
    n: int,
    salt: str = SAMPLE_SALT,
) -> Sample:
    """Draw up to ``n`` plates from one split.

    ``available`` maps dish id to (image bytes, image md5) from the bucket listing.
    Pool = split ids with an image; excluded dishes are logged with a reason; one scan
    per plate group is kept; groups are taken in salted-hash order.
    """
    pool = [d for d in dict.fromkeys(split_ids) if d in available]
    exclusions = []
    kept = []
    for dish_id in pool:
        reason = exclusion_reason(dish_id, meta)
        if reason:
            exclusions.append((dish_id, reason))
        else:
            kept.append(dish_id)
    groups = group_scans(kept, meta)
    chosen = representatives(groups)
    rows = []
    for group in draw_order(chosen)[:n]:
        dish_id = chosen[group]
        size, md5 = available[dish_id]
        rows.append(ManifestRow(dish_id, group, int(size), md5))
    return Sample(rows, exclusions, group_size_histogram(groups), len(pool), len(chosen))


# --- Manifests and plates -------------------------------------------------------


def write_manifest(path: str, rows: Sequence[ManifestRow]) -> None:
    """Write a manifest CSV (id, group, bytes, md5)."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(MANIFEST_FIELDS)
        for row in rows:
            writer.writerow(row)


def read_manifest(path: str) -> List[ManifestRow]:
    """Read a manifest CSV written by ``write_manifest``."""
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        return [ManifestRow(r["id"], r["group"], int(r["bytes"]), r["md5"]) for r in reader]


def manifest_path(split: str, manifest_dir: str = MANIFEST_DIR) -> str:
    """Path of the committed manifest for a split."""
    return os.path.join(manifest_dir, "n5k_%s.csv" % split)


def load_n5k(data_dir: str, split: str, manifest_dir: str = MANIFEST_DIR) -> List[Plate]:
    """Load the sampled plates of one split, in manifest (draw) order."""
    path = manifest_path(split, manifest_dir)
    if not os.path.exists(path):
        raise FileNotFoundError("no manifest for split %r: run `python -m eval.fetch_n5k sample` first" % split)
    meta = load_metadata(data_dir)
    plates, missing = [], []
    for row in read_manifest(path):
        image = os.path.join(data_dir, IMAGE_PATH.format(dish_id=row.id))
        if not os.path.exists(image):
            missing.append(row.id)
            continue
        dish = meta[row.id]
        plates.append(Plate(row.id, (image,), dish.kcal, dish.protein_g, dish.carbs_g, dish.fat_g,
                            split=split, group=row.group, source="n5k"))
    if missing:
        raise FileNotFoundError("%d sampled images are missing (first: %s): run `python -m eval.fetch_n5k images`"
                                % (len(missing), missing[0]))
    return plates


def train_mean_kcal(data_dir: str) -> Optional[float]:
    """Mean true kcal over the train split after exclusions: the 'always predict the mean' baseline."""
    meta = load_metadata(data_dir)
    ids = read_ids(os.path.join(data_dir, SPLIT_FILES["dev"]))
    values = [meta[d].kcal for d in ids if exclusion_reason(d, meta) is None]
    return sum(values) / len(values) if values else None


# --- Own label-checked meals ----------------------------------------------------


def _optional_float(value: str, column: str, row_no: int, errors: List[str]) -> Optional[float]:
    value = (value or "").strip()
    if not value:
        return None
    try:
        number = float(value)
    except ValueError:
        errors.append("row %d: %s is not a number" % (row_no, column))
        return None
    if number < 0:
        errors.append("row %d: %s is negative" % (row_no, column))
    return number


def own_split(meal_id: str, salt: str = SAMPLE_SALT) -> str:
    """Fixed dev/test assignment for a meal whose ``split`` cell is blank."""
    digest = hashlib.sha256(("%s:%s" % (salt, meal_id)).encode("utf-8")).digest()
    return "dev" if digest[0] % 2 == 0 else "test"


def _photo_paths(cell: str, photo_dir: str, row_no: int, errors: List[str]) -> Tuple[str, ...]:
    names = [p.strip() for p in (cell or "").split(";") if p.strip()]
    if not names:
        errors.append("row %d: photos is required" % row_no)
    paths = []
    for name in names:
        if os.path.isabs(name) or ".." in name.replace("\\", "/").split("/"):
            errors.append("row %d: photo %r must be a file name inside photos/" % (row_no, name))
            continue
        path = os.path.join(photo_dir, name)
        if not os.path.isfile(path):
            errors.append("row %d: photo %r not found in photos/" % (row_no, name))
        paths.append(path)
    return tuple(paths)


def _own_row(row: Dict[str, str], row_no: int, photo_dir: str, errors: List[str]) -> Optional[Plate]:
    start = len(errors)
    meal_id = (row.get("meal_id") or "").strip()
    if not meal_id:
        errors.append("row %d: meal_id is required" % row_no)
    photos = _photo_paths(row.get("photos", ""), photo_dir, row_no, errors)
    kcal_cell = (row.get("kcal_label") or "").strip()
    kcal = _optional_float(kcal_cell, "kcal_label", row_no, errors)
    if not kcal_cell:
        errors.append("row %d: kcal_label is required" % row_no)
    elif kcal == 0:
        errors.append("row %d: kcal_label must be above 0" % row_no)
    basis = (row.get("label_basis") or "").strip()
    if basis not in LABEL_BASES:
        errors.append("row %d: label_basis must be one of %s" % (row_no, ", ".join(LABEL_BASES)))
    fraction = _optional_float(row.get("portion_fraction", ""), "portion_fraction", row_no, errors)
    fraction = 1.0 if fraction is None else fraction
    if not 0 < fraction <= 10:
        errors.append("row %d: portion_fraction must be above 0 and at most 10" % row_no)
    visible = (row.get("label_visible_in_photo") or "").strip().lower()
    if visible not in _TRUE | _FALSE:
        errors.append("row %d: label_visible_in_photo must be true or false" % row_no)
    split = (row.get("split") or "").strip().lower() or own_split(meal_id)
    if split not in SPLITS:
        errors.append("row %d: split must be dev or test" % row_no)
    macros = [_optional_float(row.get(c, ""), c, row_no, errors) for c in ("protein_g", "carbs_g", "fat_g")]
    if len(errors) > start:
        return None
    protein, carbs, fat = (None if m is None else m * fraction for m in macros)
    return Plate(meal_id, photos, kcal * fraction, protein, carbs, fat, split=split, group=meal_id,
                 note=(row.get("note") or "").strip(), label_visible=visible in _TRUE, source="own")


def load_own_meals(directory: Optional[str]) -> List[Plate]:
    """Load ``meals.csv`` from an own-meals folder (outside the repo).

    Columns: meal_id, photos (``;``-separated names inside ``photos/``), kcal_label
    (required), protein_g, carbs_g, fat_g (optional), label_basis (whole_pack,
    per_serving or per_100g_weighed), portion_fraction (default 1), label_visible_in_photo,
    note, split (blank = fixed salted-hash assignment). ``kcal_label`` is the labelled
    energy of the reference amount; truth = kcal_label x portion_fraction (macros alike).

    Returns an empty list, with a message on stderr, when the folder or CSV is missing.
    Raises ValueError listing every bad row by its line number (header = row 1).
    """
    csv_path = os.path.join(directory or "", "meals.csv")
    if not directory or not os.path.isfile(csv_path):
        print("own meals: no meals.csv found (set OWN_MEALS_DIR or --own-dir); 0 meals loaded", file=sys.stderr)
        return []
    with open(csv_path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        missing = [c for c in OWN_REQUIRED if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError("meals.csv: missing required columns: %s" % ", ".join(missing))
        rows = list(reader)
    errors: List[str] = []
    plates: List[Plate] = []
    seen = set()
    photo_dir = os.path.join(directory, "photos")
    for row_no, row in enumerate(rows, 2):
        plate = _own_row(row, row_no, photo_dir, errors)
        if plate is None:
            continue
        if plate.plate_id in seen:
            errors.append("row %d: duplicate meal_id" % row_no)
            continue
        seen.add(plate.plate_id)
        plates.append(plate)
    if errors:
        raise ValueError("meals.csv has %d problem(s):\n  %s" % (len(errors), "\n  ".join(errors)))
    return plates


def load_plates(dataset: str, split: str, data_dir: Optional[str] = None, own_dir: Optional[str] = None) -> List[Plate]:
    """Load the plates of one dataset split: ``fixture``, ``n5k`` or ``own``."""
    if dataset == "fixture":
        return load_n5k(FIXTURE_N5K_DIR, split, os.path.join(FIXTURE_N5K_DIR, "manifests"))
    if dataset == "n5k":
        return load_n5k(data_dir or DEFAULT_N5K_DIR, split)
    if dataset == "own":
        return [p for p in load_own_meals(own_dir) if p.split == split]
    raise ValueError("unknown dataset %r" % dataset)


def baseline_mean(dataset: str, data_dir: Optional[str] = None) -> Optional[float]:
    """Train-split mean kcal for the baseline, or None where no train split exists (own meals)."""
    if dataset == "fixture":
        return train_mean_kcal(FIXTURE_N5K_DIR)
    if dataset == "n5k":
        return train_mean_kcal(data_dir or DEFAULT_N5K_DIR)
    return None
