"""Fetch the Nutrition5k files this eval needs, in separately approved stages.

    python -m eval.fetch_n5k metadata              # stage 1: 7 small files, 2,437,100 bytes
    python -m eval.fetch_n5k sample --dry-run      # bucket listing only: draws the sample, prints exact bytes
    python -m eval.fetch_n5k sample                # same, and writes eval/manifests/n5k_{dev,test}.csv
    python -m eval.fetch_n5k images --dry-run      # bytes still to download for the manifests
    python -m eval.fetch_n5k images --max-bytes N  # stage 2: the sampled overhead photos

Files land in the git-ignored ``data/n5k/`` (``--data-dir``). Every file is checked
against the bucket's md5 (base64) before it is kept. The full dataset archive is
never requested. ``HttpTransport`` is the only code that touches the network.
"""
from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import json
import os
import sys
import urllib.parse
import urllib.request
from typing import Dict, List, Optional, Sequence, Tuple

from eval import datasets

BASE_URL = "https://storage.googleapis.com/nutrition5k_dataset/nutrition5k_dataset/"
LISTING_URL = "https://storage.googleapis.com/storage/v1/b/nutrition5k_dataset/o"
LISTING_PREFIX = "nutrition5k_dataset/imagery/realsense_overhead/"
LISTING_FIELDS = "nextPageToken,items(name,size,md5Hash)"
MAX_LISTING_PAGES = 100

# Stage 1 objects with their published sizes and md5 (base64), from the bucket listing.
METADATA_OBJECTS: Dict[str, Tuple[int, str]] = {
    "metadata/dish_metadata_cafe1.csv": (2206282, "fZNsOz9wqH/TY8+gz5KYvA=="),
    "metadata/dish_metadata_cafe2.csv": (101817, "Z3hWHvTaHKVLnaB0f5gZjw=="),
    "dish_ids/splits/rgb_test_ids.txt": (11344, "XYnS2uEktN/z80aKsktCyg=="),
    "dish_ids/splits/rgb_train_ids.txt": (64944, "YbE3lJ42vlbJKNVpsn1W+Q=="),
    "dish_ids/splits/depth_test_ids.txt": (8112, "K69jxlC3DXEWs26bogan5g=="),
    "dish_ids/splits/depth_train_ids.txt": (44128, "pvkAgQOg3kYOEDVciCmb8Q=="),
    "dish_ids/README": (473, "/BX0f72WD8wYXNFjCByKmQ=="),
}
DEFAULT_N_TEST = 150
DEFAULT_N_DEV = 50
EXCLUSIONS_FILE = "n5k_exclusions.csv"


class FetchError(Exception):
    """A download failed its size or md5 check."""


class HttpTransport:
    """Stdlib HTTPS transport. The only network code in the eval."""

    def get_json(self, url: str) -> dict:
        """GET a JSON document."""
        with urllib.request.urlopen(url, timeout=60) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def download(self, url: str, dest: str) -> None:
        """Stream ``url`` into ``dest``."""
        with urllib.request.urlopen(url, timeout=120) as resp, open(dest, "wb") as fh:
            while True:
                chunk = resp.read(1 << 16)
                if not chunk:
                    break
                fh.write(chunk)


def md5_b64(path: str) -> str:
    """md5 of a file as base64, the format of the bucket's ``md5Hash`` field."""
    digest = hashlib.md5()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            digest.update(chunk)
    return base64.b64encode(digest.digest()).decode("ascii")


def listing_url(page_token: Optional[str] = None) -> str:
    """URL of one page of the overhead-imagery listing."""
    params = [("prefix", LISTING_PREFIX), ("maxResults", "1000"), ("fields", LISTING_FIELDS)]
    if page_token:
        params.append(("pageToken", page_token))
    return LISTING_URL + "?" + urllib.parse.urlencode(params)


def images_from_items(items: Sequence[dict]) -> Dict[str, Tuple[int, str]]:
    """Keep ``.../<dish id>/rgb.png`` items: {dish id: (bytes, md5)}."""
    out = {}
    for item in items:
        name = item.get("name", "")
        if name.startswith(LISTING_PREFIX) and name.endswith("/rgb.png"):
            dish_id = name[len(LISTING_PREFIX):].split("/")[0]
            out[dish_id] = (int(item["size"]), item["md5Hash"])
    return out


def fetch_listing(transport) -> List[dict]:
    """Every listing item, following ``nextPageToken`` (11 pages for the real bucket)."""
    items: List[dict] = []
    token = None
    for _ in range(MAX_LISTING_PAGES):
        page = transport.get_json(listing_url(token))
        items.extend(page.get("items", []))
        token = page.get("nextPageToken")
        if not token:
            return items
    raise FetchError("listing did not end within %d pages" % MAX_LISTING_PAGES)


def load_listing(path: str) -> List[dict]:
    """Read a saved listing: a list of items, or a list of raw listing pages."""
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if data and isinstance(data[0], dict) and "items" in data[0]:
        return [item for page in data for item in page.get("items", [])]
    return data


def fetch_file(transport, url: str, dest: str, size: int, md5: str) -> bool:
    """Download ``url`` to ``dest`` unless an intact copy exists. Returns True if downloaded.

    The download goes to ``dest + '.part'`` and is renamed only after size and md5 match.
    """
    if os.path.exists(dest) and os.path.getsize(dest) == size and md5_b64(dest) == md5:
        return False
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    part = dest + ".part"
    try:
        transport.download(url, part)
    except OSError as exc:
        if os.path.exists(part):
            os.remove(part)
        raise FetchError("%s: download failed: %s" % (url, exc)) from None
    got_size, got_md5 = os.path.getsize(part), md5_b64(part)
    if got_size != size or got_md5 != md5:
        os.remove(part)
        raise FetchError("%s: expected %d bytes md5 %s, got %d bytes md5 %s" % (url, size, md5, got_size, got_md5))
    os.replace(part, dest)
    return True


def image_url(dish_id: str) -> str:
    """Public URL of a dish's overhead RGB image."""
    return BASE_URL + datasets.IMAGE_PATH.format(dish_id=dish_id)


# --- Commands -------------------------------------------------------------------


def cmd_metadata(args, transport, objects: Optional[Dict[str, Tuple[int, str]]] = None) -> int:
    """Stage 1: the metadata CSVs, split files and the split README."""
    objects = objects or METADATA_OBJECTS
    total = sum(size for size, _ in objects.values())
    print("stage 1: %d files, %s bytes" % (len(objects), format(total, ",")))
    for rel, (size, md5) in objects.items():
        downloaded = fetch_file(transport, BASE_URL + rel, os.path.join(args.data_dir, rel), size, md5)
        print("  %-40s %s" % (rel, "downloaded, md5 ok" if downloaded else "present, md5 ok"))
    return 0


def _print_sample(name: str, sample: datasets.Sample, wanted: int) -> None:
    print("%s: pool %d with images, %d excluded, %d plate groups, %d drawn (wanted %d)"
          % (name, sample.pool_size, len(sample.exclusions), sample.n_groups, len(sample.rows), wanted))
    print("  group-size histogram: %s" % ", ".join("%d scan(s): %d" % kv for kv in sample.histogram.items()))
    if len(sample.rows) < wanted:
        print("  warning: fewer plates available than wanted")


def cmd_sample(args, transport) -> int:
    """Listing only: draw dev and test, print exclusions and exact bytes; write manifests unless --dry-run."""
    meta = datasets.load_metadata(args.data_dir)
    items = load_listing(args.listing) if args.listing else fetch_listing(transport)
    if args.save_listing:
        with open(args.save_listing, "w", encoding="utf-8") as fh:
            json.dump(items, fh)
    available = images_from_items(items)
    split_ids = {s: datasets.read_ids(os.path.join(args.data_dir, rel)) for s, rel in datasets.SPLIT_FILES.items()}
    if args.dev_from == "test":
        combined = datasets.build_sample(split_ids["test"], meta, available, args.n_test + args.n_dev)
        test_rows, dev_rows = combined.rows[:args.n_test], combined.rows[args.n_test:]
        samples = {"test": combined}
    else:
        test = datasets.build_sample(split_ids["test"], meta, available, args.n_test)
        dev = datasets.build_sample(split_ids["dev"], meta, available, args.n_dev)
        test_rows, dev_rows = test.rows, dev.rows
        samples = {"test": test, "dev": dev}
    wanted = {"test": args.n_test + (args.n_dev if args.dev_from == "test" else 0), "dev": args.n_dev}
    for name, sample in samples.items():
        _print_sample(name, sample, wanted[name])
    exclusions = [(d, s, r) for s, sample in samples.items() for d, r in sample.exclusions]
    for dish_id, split, reason in exclusions:
        print("  excluded %s (%s): %s" % (dish_id, split, reason))
    for name, rows in (("test", test_rows), ("dev", dev_rows)):
        print("%s: %d plates, %s bytes" % (name, len(rows), format(sum(r.bytes for r in rows), ",")))
    print("total image bytes: %s" % format(sum(r.bytes for r in test_rows + dev_rows), ","))
    if args.dry_run:
        print("dry run: no manifest written")
        return 0
    datasets.write_manifest(datasets.manifest_path("test", args.manifest_dir), test_rows)
    datasets.write_manifest(datasets.manifest_path("dev", args.manifest_dir), dev_rows)
    with open(os.path.join(args.manifest_dir, EXCLUSIONS_FILE), "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(("id", "split", "reason"))
        writer.writerows(exclusions)
    print("wrote manifests to %s" % args.manifest_dir)
    return 0


def cmd_images(args, transport) -> int:
    """Stage 2: download every manifest image that is missing or fails its md5."""
    rows: List[datasets.ManifestRow] = []
    for split in ("test", "dev"):
        path = datasets.manifest_path(split, args.manifest_dir)
        if os.path.exists(path):
            rows.extend(datasets.read_manifest(path))
    if not rows:
        print("no manifests found: run `python -m eval.fetch_n5k sample` first", file=sys.stderr)
        return 2
    todo = []
    for row in rows:
        dest = os.path.join(args.data_dir, datasets.IMAGE_PATH.format(dish_id=row.id))
        if not (os.path.exists(dest) and os.path.getsize(dest) == row.bytes and md5_b64(dest) == row.md5):
            todo.append((row, dest))
    planned = sum(row.bytes for row, _ in todo)
    print("%d of %d images to download, %s bytes" % (len(todo), len(rows), format(planned, ",")))
    if args.dry_run:
        return 0
    if args.max_bytes is None or planned > args.max_bytes:
        print("refusing: pass --max-bytes of at least %d to approve this download" % planned, file=sys.stderr)
        return 2
    failures = 0
    for row, dest in todo:
        try:
            fetch_file(transport, image_url(row.id), dest, row.bytes, row.md5)
        except FetchError as exc:
            failures += 1
            print("  failed: %s" % exc, file=sys.stderr)
    print("done: %d downloaded, %d failed" % (len(todo) - failures, failures))
    return 1 if failures else 0


def build_parser() -> argparse.ArgumentParser:
    """Command-line interface."""
    parser = argparse.ArgumentParser(prog="python -m eval.fetch_n5k", description=__doc__.split("\n\n")[0])
    parser.add_argument("--data-dir", default=datasets.DEFAULT_N5K_DIR, help="download folder (git-ignored)")
    parser.add_argument("--manifest-dir", default=datasets.MANIFEST_DIR)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("metadata", help="stage 1: metadata CSVs and split files")
    sample = sub.add_parser("sample", help="listing only: draw the sample and write manifests")
    sample.add_argument("--n-test", type=int, default=DEFAULT_N_TEST)
    sample.add_argument("--n-dev", type=int, default=DEFAULT_N_DEV)
    sample.add_argument("--dev-from", choices=("train", "test"), default="train",
                        help="'test' = fallback: dev and test both from the test split, split by group")
    sample.add_argument("--listing", help="use a saved listing JSON instead of calling the bucket")
    sample.add_argument("--save-listing", help="save the fetched listing JSON here")
    sample.add_argument("--dry-run", action="store_true", help="print the draw and bytes; write nothing")
    images = sub.add_parser("images", help="stage 2: download the sampled images")
    images.add_argument("--dry-run", action="store_true", help="print bytes still to download")
    images.add_argument("--max-bytes", type=int, help="approved download ceiling in bytes (required)")
    return parser


def main(argv: Optional[Sequence[str]] = None, transport=None) -> int:
    """Entry point; ``transport`` is injectable so tests never touch the network."""
    args = build_parser().parse_args(argv)
    transport = transport or HttpTransport()
    commands = {"metadata": cmd_metadata, "sample": cmd_sample, "images": cmd_images}
    try:
        return commands[args.command](args, transport)
    except (FileNotFoundError, FetchError) as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2 if isinstance(exc, FileNotFoundError) else 1


if __name__ == "__main__":
    sys.exit(main())
