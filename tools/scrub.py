"""Pre-publish scrub: find private or identifying content before the repository goes public.

    PCR_SCRUB_PRIVATE=<list outside the repo> python3 tools/scrub.py [ROOT]

Checks every publishable file under ROOT (``git ls-files`` in a git checkout, else a
walk that honours the root ``.gitignore``):

1. generic patterns from ``tools/scrub_patterns.txt`` (regex, case-insensitive);
2. private strings from the file named by env ``PCR_SCRUB_PRIVATE``: one exact
   string per line (case-insensitive, whole words where the string starts or ends
   with a letter or digit), or ``re:<regex>``. That file never lives in the repo, and
   its hits are reported by list line number only, never echoed;
3. image metadata: PNG text, EXIF and time chunks; JPEG APP1 (EXIF/XMP), APP13 and
   comment segments; WebP EXIF/XMP chunks. Other image formats cannot be verified
   and are flagged;
4. files that must never be published: environment files, keys, the eval cache,
   raw per-plate output, own-meal logs, downloaded data, private adapters, OS litter.

Prints a per-file report and a hit count per file. Exit 1 on any hit, 0 when clean,
2 on a usage error. Without ``PCR_SCRUB_PRIVATE`` it warns and skips check 2
(``--require-private`` makes that an error).
"""
from __future__ import annotations

import argparse
import fnmatch
import os
import re
import struct
import subprocess
import sys
from typing import Dict, List, Optional, Pattern, Sequence, Tuple

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_ROOT = os.path.dirname(TOOLS_DIR)
DEFAULT_PATTERNS = os.path.join(TOOLS_DIR, "scrub_patterns.txt")
PRIVATE_ENV = "PCR_SCRUB_PRIVATE"
SNIPPET = 40

PRIVATE_FILES: Tuple[Tuple[str, str], ...] = (
    (r"(^|/)\.env$", "environment file"),
    (r"(^|/)\.env\.(?!example$)[^/]+$", "environment file"),
    (r"\.(pem|key|p12|pfx)$", "key or certificate"),
    (r"(^|/)id_(rsa|dsa|ecdsa|ed25519)", "SSH key"),
    (r"(^|/)eval/cache/", "eval cache (raw model output)"),
    (r"(^|/)per_plate\.jsonl$", "raw per-plate eval output"),
    (r"(^|/)data/", "downloaded or private data"),
    (r"^(?!(eval|tests)/fixtures/)(.*/)?meals\.csv$", "own-meal log"),
    (r"(^|/)scrub_private\.txt$", "private scrub list"),
    (r"(^|/)cli_backend\.py$", "private CLI adapter"),
    (r"(^|/)worker\.py$", "private worker"),
    (r"(^|/)local/", "private local folder"),
    (r"(^|/)\.DS_Store$", "OS metadata file"),
    (r"(^|/)__pycache__/|\.pyc$", "build litter"),
)
UNVERIFIABLE_IMAGES = (".heic", ".heif", ".gif", ".tif", ".tiff", ".avif")
PNG_METADATA = {b"tEXt", b"zTXt", b"iTXt", b"eXIf", b"tIME"}
JPEG_METADATA = {0xE1: "APP1 (EXIF/XMP)", 0xED: "APP13 (IPTC)", 0xFE: "comment"}

Hit = Tuple[Optional[int], str]


# --- Inputs ---------------------------------------------------------------------


def read_rules(path: str) -> List[str]:
    """Non-blank, non-comment lines of a rules file."""
    with open(path, encoding="utf-8") as fh:
        return [line.rstrip("\n") for line in fh if line.strip() and not line.lstrip().startswith("#")]


def compile_patterns(lines: Sequence[str]) -> List[Tuple[str, Pattern]]:
    """Generic patterns: each line is a case-insensitive regex."""
    return [(line, re.compile(line, re.IGNORECASE)) for line in lines]


def compile_private(lines: Sequence[str]) -> List[Tuple[int, Pattern]]:
    """Private entries, numbered by position in the list: exact strings, or ``re:`` regexes."""
    out = []
    for number, line in enumerate(lines, 1):
        text = line.strip()
        if text.startswith("re:"):
            out.append((number, re.compile(text[3:], re.IGNORECASE)))
            continue
        start = r"\b" if re.match(r"\w", text[0]) else ""
        end = r"\b" if re.match(r"\w", text[-1]) else ""
        out.append((number, re.compile(start + re.escape(text) + end, re.IGNORECASE)))
    return out


# --- Publishable files ----------------------------------------------------------


def _gitignore_rules(root: str) -> List[Tuple[bool, str, bool, bool]]:
    """Root .gitignore as (negated, pattern, directory only, anchored) tuples."""
    path = os.path.join(root, ".gitignore")
    if not os.path.isfile(path):
        return []
    rules = []
    for line in read_rules(path):
        negated = line.startswith("!")
        pattern = line[1:] if negated else line
        dir_only = pattern.endswith("/")
        pattern = pattern.rstrip("/")
        anchored = "/" in pattern
        rules.append((negated, pattern.lstrip("/"), dir_only, anchored))
    return rules


def is_ignored(rel: str, is_dir: bool, rules) -> bool:
    """Simplified gitignore matching (last matching rule wins)."""
    ignored = False
    name = rel.rsplit("/", 1)[-1]
    for negated, pattern, dir_only, anchored in rules:
        if dir_only and not is_dir:
            continue
        hit = fnmatch.fnmatchcase(rel, pattern) if anchored else fnmatch.fnmatchcase(name, pattern)
        if hit:
            ignored = not negated
    return ignored


def publishable_files(root: str) -> Tuple[List[str], str]:
    """Relative paths that would be published, and how they were found."""
    if os.path.isdir(os.path.join(root, ".git")):
        try:
            out = subprocess.run(["git", "-C", root, "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                                 capture_output=True, timeout=60)
            if out.returncode == 0:
                files = [p for p in out.stdout.decode("utf-8").split("\0") if p]
                return sorted(f for f in files if os.path.isfile(os.path.join(root, f))), "git ls-files"
        except (OSError, subprocess.SubprocessError):
            pass
    rules = _gitignore_rules(root)
    found = []
    for folder, dirs, files in os.walk(root):
        rel_folder = os.path.relpath(folder, root).replace(os.sep, "/")
        prefix = "" if rel_folder == "." else rel_folder + "/"
        dirs[:] = sorted(d for d in dirs if d != ".git" and not is_ignored(prefix + d, True, rules))
        found += [prefix + f for f in files if not is_ignored(prefix + f, False, rules)]
    return sorted(found), "walk with root .gitignore"


# --- Checks ---------------------------------------------------------------------


def private_file_reason(rel: str) -> Optional[str]:
    """Why a path must never be published, or None."""
    for pattern, reason in PRIVATE_FILES:
        if re.search(pattern, rel):
            return reason
    return None


def png_metadata(data: bytes) -> List[str]:
    """Metadata chunk types found in a PNG."""
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ["not a valid PNG"]
    found, pos = [], 8
    while pos + 8 <= len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        if kind in PNG_METADATA:
            found.append("PNG %s chunk" % kind.decode("latin-1"))
        if kind == b"IEND":
            return found
        pos += 12 + length
    return found + ["PNG ends without IEND"]


def jpeg_metadata(data: bytes) -> List[str]:
    """Metadata segments found in a JPEG, read marker by marker up to the image data."""
    if not data.startswith(b"\xff\xd8"):
        return ["not a valid JPEG"]
    found, pos = [], 2
    while pos + 4 <= len(data):
        if data[pos] != 0xFF:
            return found + ["JPEG marker expected at byte %d" % pos]
        marker = data[pos + 1]
        if marker in (0xD9, 0xDA):
            return found
        if marker == 0x01 or 0xD0 <= marker <= 0xD7 or marker == 0xFF:
            pos += 1 if marker == 0xFF else 2
            continue
        length = struct.unpack(">H", data[pos + 2:pos + 4])[0]
        if marker in JPEG_METADATA:
            found.append("JPEG %s segment" % JPEG_METADATA[marker])
        pos += 2 + length
    return found


def webp_metadata(data: bytes) -> List[str]:
    """EXIF or XMP chunks found in a WebP file."""
    if data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        return ["not a valid WebP"]
    found, pos = [], 12
    while pos + 8 <= len(data):
        kind, length = data[pos:pos + 4], struct.unpack("<I", data[pos + 4:pos + 8])[0]
        if kind in (b"EXIF", b"XMP "):
            found.append("WebP %s chunk" % kind.decode("latin-1").strip())
        pos += 8 + length + (length & 1)
    return found


def image_problems(rel: str, data: bytes) -> Optional[List[str]]:
    """Metadata problems for an image file, or None if the file is not an image."""
    ext = os.path.splitext(rel)[1].lower()
    if ext == ".png":
        return png_metadata(data)
    if ext in (".jpg", ".jpeg"):
        return jpeg_metadata(data)
    if ext == ".webp":
        return webp_metadata(data)
    if ext in UNVERIFIABLE_IMAGES:
        return ["%s metadata cannot be checked: convert to PNG or JPEG" % ext]
    return None


def scan_text(text: str, patterns, private, skip_patterns: bool) -> List[Hit]:
    """Pattern and private-string hits, line by line."""
    hits: List[Hit] = []
    for number, line in enumerate(text.splitlines(), 1):
        if not skip_patterns:
            for source, regex in patterns:
                for match in regex.finditer(line):
                    hits.append((number, "pattern %r matched %r" % (source, match.group()[:SNIPPET])))
        for index, regex in private:
            if regex.search(line):
                hits.append((number, "private string #%d" % index))
    return hits


def scan_file(root: str, rel: str, patterns, private, patterns_rel: Optional[str]) -> List[Hit]:
    """Every hit for one publishable file."""
    hits: List[Hit] = []
    reason = private_file_reason(rel)
    if reason:
        hits.append((None, "private file: %s" % reason))
    with open(os.path.join(root, rel), "rb") as fh:
        data = fh.read()
    problems = image_problems(rel, data)
    if problems is not None:
        hits += [(None, "image metadata: %s" % p) for p in problems]
        return hits
    if b"\x00" in data[:8192]:
        return hits
    text = data.decode("utf-8", errors="replace")
    return hits + scan_text(text, patterns, private, skip_patterns=rel == patterns_rel)


def scrub(root: str, patterns, private, patterns_path: str) -> Tuple[Dict[str, List[Hit]], List[str], str]:
    """Scan every publishable file; return {path: hits} for files with hits, all files, and the file source."""
    files, how = publishable_files(root)
    patterns_rel = os.path.relpath(os.path.abspath(patterns_path), os.path.abspath(root)).replace(os.sep, "/")
    results = {}
    for rel in files:
        hits = scan_file(root, rel, patterns, private, patterns_rel)
        if hits:
            results[rel] = hits
    return results, files, how


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Command-line entry point."""
    parser = argparse.ArgumentParser(description="Pre-publish scrub for this repository.")
    parser.add_argument("root", nargs="?", default=DEFAULT_ROOT)
    parser.add_argument("--patterns", default=DEFAULT_PATTERNS)
    parser.add_argument("--require-private", action="store_true", help="fail when %s is not set" % PRIVATE_ENV)
    args = parser.parse_args(argv)
    patterns = compile_patterns(read_rules(args.patterns))
    private_path = os.environ.get(PRIVATE_ENV)
    if not private_path:
        print("warning: %s is not set, so private strings were NOT checked" % PRIVATE_ENV, file=sys.stderr)
        if args.require_private:
            return 2
        private = []
    elif not os.path.isfile(private_path):
        print("error: %s does not name a readable file" % PRIVATE_ENV, file=sys.stderr)
        return 2
    else:
        private = compile_private(read_rules(private_path))
    results, files, how = scrub(args.root, patterns, private, args.patterns)
    print("scrub: %d publishable files (%s), %d patterns, %d private strings"
          % (len(files), how, len(patterns), len(private)))
    for rel, hits in results.items():
        print("%s: %d hit(s)" % (rel, len(hits)))
        for line, message in hits:
            print("  %s%s" % ("" if line is None else "line %d: " % line, message))
    print("\nHits per file:")
    for rel, hits in results.items():
        print("  %4d  %s" % (len(hits), rel))
    total = sum(len(h) for h in results.values())
    print("total: %d hit(s) in %d file(s)" % (total, len(results)))
    return 1 if results else 0


if __name__ == "__main__":
    sys.exit(main())
