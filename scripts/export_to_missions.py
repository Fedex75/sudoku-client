#!/usr/bin/env python3
"""
Export scraped KenKen puzzles (scripts/puzzles/*.json) into src/data/missions.json,
in a compact "m" string format consistent with the app's existing mission encoding.

Format of a kenken "m" string (5 space-separated fields):

    {n} {givensRLE} {solutionFlat} {cageIdsFlat} {cageClues}

- n            : grid size, e.g. "9"
- givensRLE    : n*n given-digits ('0' = blank, else the pre-filled digit),
                 row-major (index = y*n + x), run-length-encoded with the SAME
                 scheme already used for classic/killer/etc (see
                 src/utils/Decoder.ts's decodeMissionString) so it can be
                 decoded with that existing utility as-is.
- solutionFlat : n*n raw solution digits (1..n), row-major, uncompressed.
- cageIdsFlat  : n*n characters, one per cell, row-major. Each character is a
                 base62 index ("0123456789abcdefghijklmnopqrstuvwxyz
                 ABCDEFGHIJKLMNOPQRSTUVWXYZ") into the cage list -- i.e. which
                 cage that cell belongs to. A single-cell "given" cage gets its
                 own id like any other cage.
- cageClues    : the op + target for every cage, concatenated with NO
                 separator, in cage-index order (matching the ids used in
                 cageIdsFlat: index 0 is the cage whose cells are marked '0',
                 etc). Each entry is one operator character (+, -, *, /)
                 immediately followed by the target's decimal digits -- e.g.
                 "+11*336+16". This is unambiguous to parse because operator
                 characters never appear inside a number: scan char by char,
                 an operator starts a new cage entry and digits accumulate the
                 target until the next operator. A single-cell "given" cage is
                 stored as "+<digit>" (a trivial degenerate sum), so no
                 special-cased 5th operator is needed -- treat any cage whose
                 cageIdsFlat cell-count is 1 as a given/pre-filled cell rather
                 than a cage needing a clue box, if that's how you want to
                 render it.

This keeps the real operator and target per cage (not just a sum), so a real
multi-operator KenKen can be built on top of it later -- it does NOT assume
anything about how cages are rendered or solved; it's just a decode contract.

Usage:
    python3 export_to_missions.py
"""

import json
import glob
from pathlib import Path
from collections import defaultdict

ROOT = Path(__file__).resolve().parent.parent
PUZZLES_DIR = ROOT / "scripts" / "puzzles"
MISSIONS_PATH = ROOT / "src" / "data" / "missions.json"

# Same alphabet as src/utils/Decoder.ts's decodeMissionString.
RLE_ENCODER = '.:;!$%&()*+,-/<=>?@abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ[]^_`{}|~#'

CAGE_ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"

# kenkenpuzzle.com has 4 free difficulty tiers (easiest/easy/medium/hard);
# "expert" is premium-only and was never scraped. The app's DifficultyName
# type is easy/medium/hard/expert/evil/unrated -- there's no "easiest" bucket,
# so easiest and easy are merged into "easy" rather than inventing a new name.
DIFFICULTY_MAP = {
    "easiest": "easy",
    "easy": "easy",
    "medium": "medium",
    "hard": "hard",
}
DIFFICULTY_CHAR = {"easy": "e", "medium": "m", "hard": "h"}
MODE_CHAR = "e"  # kenken's GameModeIdentifier, see src/utils/Difficulties.ts


def rle_encode(flat_digits):
    out = []
    i = 0
    n = len(flat_digits)
    while i < n:
        if flat_digits[i] != "0":
            out.append(flat_digits[i])
            i += 1
        else:
            run = 0
            while i < n and flat_digits[i] == "0" and run < len(RLE_ENCODER):
                run += 1
                i += 1
            out.append(RLE_ENCODER[run - 1])
    return "".join(out)


def encode_mission(d):
    n = d["size"]
    sol = d["solution"]
    solution_flat = "".join(str(v) for row in sol for v in row)

    givens_flat = ["0"] * (n * n)
    for cg in d["cages"]:
        if cg["op"] == "GIVEN":
            r, c = cg["cells"][0]
            givens_flat[r * n + c] = str(sol[r][c])
    givens_encoded = rle_encode("".join(givens_flat))

    if len(d["cages"]) > len(CAGE_ALPHABET):
        raise ValueError(f"puzzle {d['id']} has {len(d['cages'])} cages, "
                          f"more than the {len(CAGE_ALPHABET)}-symbol cage alphabet supports")

    cage_id_of = {}
    clue_parts = []
    for idx, cg in enumerate(d["cages"]):
        ch = CAGE_ALPHABET[idx]
        for (r, c) in cg["cells"]:
            cage_id_of[(r, c)] = ch
        op = "+" if cg["op"] == "GIVEN" else cg["op"]
        clue_parts.append(f"{op}{cg['target']}")
    cage_ids_flat = "".join(cage_id_of[(r, c)] for r in range(n) for c in range(n))
    cage_clues = "".join(clue_parts)

    return f"{n} {givens_encoded} {solution_flat} {cage_ids_flat} {cage_clues}"


def main():
    files = sorted(PUZZLES_DIR.glob("*.json"))
    print(f"reading {len(files)} puzzle files from {PUZZLES_DIR}")

    buckets = defaultdict(list)  # difficulty -> list of {id, m}
    skipped_no_solution = 0

    for f in files:
        d = json.loads(f.read_text())
        if d.get("solution") is None:
            skipped_no_solution += 1
            continue

        difficulty = DIFFICULTY_MAP[d["level"]]
        diff_char = DIFFICULTY_CHAR[difficulty]
        mission_id = f"{MODE_CHAR}{diff_char}{d['id']}"
        m = encode_mission(d)
        buckets[difficulty].append({"id": mission_id, "m": m})

    if skipped_no_solution:
        print(f"[warn] skipped {skipped_no_solution} puzzles with no solution")

    missions = json.loads(MISSIONS_PATH.read_text())
    missions["kenken"] = {
        "easy": buckets["easy"],
        "medium": buckets["medium"],
        "hard": buckets["hard"],
    }

    MISSIONS_PATH.write_text(json.dumps(missions, indent=4) + "\n")

    total = sum(len(v) for v in buckets.values())
    print(f"\nwrote {total} kenken missions to {MISSIONS_PATH}:")
    for diff in ("easy", "medium", "hard"):
        print(f"  {diff}: {len(buckets[diff])}")
    print(f"\n{MISSIONS_PATH} size: {MISSIONS_PATH.stat().st_size / 1e6:.2f} MB")


if __name__ == "__main__":
    main()
