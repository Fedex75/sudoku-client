#!/usr/bin/env python3
"""
Scrape KenKen puzzles (definition + solved grid) from kenkenpuzzle.com by
sequential puzzle number.

How it works
------------
- POSTs a puzzle number to /find_puzzle (the same request the "Enter Puzzle #"
  box on the site makes), then GETs /game, which embeds the puzzle as a
  base64-encoded JSON blob (`atob('...')`) inside an inline <script>.
- Decodes that blob to recover the grid size, difficulty, operations, and a
  compact cage encoding (target/operator grids + vertical/horizontal
  cage-boundary grids).
- Reconstructs cages from the boundary grids with union-find.
- Solves the puzzle locally with a constraint backtracker to get the actual
  solution grid, since the site does not send the solution for an unsolved
  puzzle.
- Skips puzzle numbers that don't exist: on an invalid id, the site silently
  re-serves the last successfully loaded puzzle, so validity is checked by
  comparing the returned id to the requested one.

Usage
-----
    pip install requests
    python3 kenken_scraper.py --start 1 --end 220000 --out ./puzzles \
        --sizes 9 --ops adms

Notes
-----
- Empirically (checked manually before writing this script), valid puzzle
  numbers on this site run from 1 up to roughly 219,500 -- not the 999,999
  the input field allows. The scraper does not stop itself at invalid ids; it
  will scan the whole --start/--end range you give it, so pick --end
  accordingly (or expect a long tail of skipped invalid ids near 999,999).
- Sizes/difficulty are NOT monotonic with puzzle number (e.g. #200000 is an
  8x8 medium, #210000 is a 7x7 medium, #216000-#218000 are 9x9 hard) so there
  is no shortcut to only requesting a wanted subset -- you have to fetch and
  then classify.
- Progress is checkpointed to <out>/.progress (or --progress-file) after every
  id, so Ctrl+C and re-running with the same --out picks up right after the
  last id checked, without redoing ids that were already fetched -- whether
  they were saved, skipped by the size/ops filter, or invalid. Pass --restart
  to ignore the checkpoint and start over from --start.
- There is no delay between requests -- back off with Ctrl+C if the site
  starts responding slowly or with errors.
"""

import argparse
import base64
import json
import re
import sys
import time
from pathlib import Path

import requests

BASE = "https://www.kenkenpuzzle.com"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")

TOKEN_RE = re.compile(r'name="authenticity_token" value="([^"]*)"')
ATOB_RE = re.compile(r"atob\('([^']+)'\)")

OP_NAMES = {"a": "+", "as": "+-", "dm": "*/", "adms": "+-*/", "admsw": "+-*/ (no-op)"}


class PuzzleNotFound(Exception):
    pass


class KenKenSession:
    def __init__(self):
        self.s = requests.Session()
        self.s.headers["User-Agent"] = UA
        r = self.s.get(f"{BASE}/play_now", timeout=15)
        r.raise_for_status()
        self.token = self._extract_token(r.text)

    @staticmethod
    def _extract_token(html):
        m = TOKEN_RE.search(html)
        if not m:
            raise RuntimeError("Could not find CSRF token on page (layout may have changed)")
        return m.group(1)

    def fetch_raw(self, puzzle_id):
        """POST the puzzle number, then GET the game page. Returns decoded
        puzzle_data dict, or raises PuzzleNotFound if the id doesn't exist."""
        r = self.s.post(
            f"{BASE}/find_puzzle",
            data={"authenticity_token": self.token, "puzzle_id": str(puzzle_id)},
            headers={"Referer": f"{BASE}/game"},
            timeout=15,
        )
        r.raise_for_status()

        r = self.s.get(f"{BASE}/game", timeout=15)
        r.raise_for_status()
        self.token = self._extract_token(r.text)

        m = ATOB_RE.search(r.text)
        if not m:
            raise PuzzleNotFound(puzzle_id)
        data = json.loads(base64.b64decode(m.group(1)).decode("utf-8"))
        if data["id"] != puzzle_id:
            # site fell back to the last valid puzzle -> this id doesn't exist
            raise PuzzleNotFound(puzzle_id)
        return data

    def fetch_solution(self, puzzle_id):
        """Hit the same /request_solution endpoint the site's own "Solution"
        button uses. It's stateless (no prior find_puzzle/game needed, just
        the id) and returns the authoritative solved grid as {"array": [[...]]}.
        Far faster and more reliable than solving locally."""
        r = self.s.get(f"{BASE}/request_solution", params={"id": puzzle_id}, timeout=15)
        r.raise_for_status()
        return r.json()["array"]


def build_cages(data):
    """Parse the compact 'A/T/S/V/H' text block into a list of cages."""
    n = data["size"]
    lines = data["data"].split("\r\n")

    sections, cur, buf = {}, None, []
    for line in lines:
        if line in ("A", "T", "S", "V", "H"):
            if cur:
                sections[cur] = buf
            cur, buf = line, []
        else:
            buf.append(line)
    if cur:
        sections[cur] = buf

    def grid(key):
        return [l.split() for l in sections[key] if l.strip()]

    T, S, V, H = grid("T"), grid("S"), grid("V"), grid("H")

    # Union-find over cells using the vertical (V) and horizontal (H)
    # boundary grids: a '0' means no wall -> the two cells are in the same
    # cage. Verified against real puzzles: number of resulting groups always
    # equals the number of non-zero cells in T (one target label per cage).
    parent = list(range(n * n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    for r in range(n):
        for c in range(n - 1):
            if V[r][c] == "0":
                union(r * n + c, r * n + c + 1)
    for c in range(n):
        for r in range(n - 1):
            if H[c][r] == "0":
                union(r * n + c, (r + 1) * n + c)

    groups = {}
    for i in range(n * n):
        groups.setdefault(find(i), []).append(i)

    cages = []
    for cells in groups.values():
        label_cells = [i for i in cells if T[i // n][i % n] != "0"]
        if len(label_cells) != 1:
            raise ValueError(f"expected exactly one labeled cell per cage, got {len(label_cells)}")
        lc = label_cells[0]
        target = int(T[lc // n][lc % n])
        op = S[lc // n][lc % n] if len(cells) > 1 else "GIVEN"
        cages.append({
            "cells": sorted((i // n, i % n) for i in cells),
            "target": target,
            "op": op,
        })
    return cages


class Unsolvable(Exception):
    pass


def solve(n, cages, time_limit=90.0):
    """Backtracking solver with row/col + cage-bound pruning and MRV cell
    ordering. Assumes (as published KenKen puzzles guarantee) a unique
    solution, so it returns on the first one found.
    """
    deadline = time.monotonic() + time_limit
    cage_of = {}
    for idx, cg in enumerate(cages):
        for r, c in cg["cells"]:
            cage_of[(r, c)] = idx

    grid_vals = [[0] * n for _ in range(n)]

    def cage_bound(cell, val):
        cg = cages[cage_of[cell]]
        cells, op, target = cg["cells"], cg["op"], cg["target"]
        filled = [grid_vals[r][c] for r, c in cells if (r, c) != cell and grid_vals[r][c]]
        k_left = sum(1 for r, c in cells if (r, c) != cell and grid_vals[r][c] == 0)

        if op == "GIVEN":
            return val == target
        if op == "+":
            s = sum(filled) + val
            if k_left == 0:
                return s == target
            rem = target - s
            return k_left <= rem <= k_left * n
        if op == "*":
            p = val
            for v in filled:
                p *= v
            if k_left == 0:
                return p == target
            if p == 0 or target % p != 0:
                return False
            rem = target // p
            return 1 <= rem <= n ** k_left
        if op in ("-", "/"):
            other = next((r, c) for r, c in cells if (r, c) != cell)
            ov = grid_vals[other[0]][other[1]]
            if ov == 0:
                return True
            if op == "-":
                return abs(val - ov) == target
            hi, lo = max(val, ov), min(val, ov)
            return lo != 0 and hi % lo == 0 and hi // lo == target
        raise ValueError(op)

    def domain(cell):
        r, c = cell
        used = {grid_vals[r][cc] for cc in range(n) if grid_vals[r][cc]} | \
               {grid_vals[rr][c] for rr in range(n) if grid_vals[rr][c]}
        return [v for v in range(1, n + 1) if v not in used and cage_bound(cell, v)]

    def backtrack():
        if time.monotonic() > deadline:
            raise TimeoutError()
        empties = [(r, c) for r in range(n) for c in range(n) if grid_vals[r][c] == 0]
        if not empties:
            return True
        best_cell, best_dom = None, None
        for cell in empties:
            d = domain(cell)
            if not d:
                return False
            if best_dom is None or len(d) < len(best_dom):
                best_cell, best_dom = cell, d
                if len(d) == 1:
                    break
        for val in best_dom:
            r, c = best_cell
            grid_vals[r][c] = val
            if backtrack():
                return True
            grid_vals[r][c] = 0
        return False

    try:
        if backtrack():
            return grid_vals
    except TimeoutError:
        pass
    return None


def read_progress(path):
    try:
        return int(path.read_text().strip())
    except (FileNotFoundError, ValueError):
        return None


def write_progress(path, puzzle_id):
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(str(puzzle_id))
    tmp.replace(path)


def scrape(args):
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    progress_path = Path(args.progress_file) if args.progress_file else out_dir / ".progress"

    start = args.start
    if args.restart:
        if progress_path.exists():
            progress_path.unlink()
    else:
        last_done = read_progress(progress_path)
        if last_done is not None and last_done + 1 > start:
            print(f"[resume] {progress_path} says the last id checked was #{last_done} "
                  f"-- resuming from #{last_done + 1}")
            start = last_done + 1

    if start > args.end:
        print(f"[done] resume point #{start} is already past --end {args.end}; nothing to do.")
        return

    wanted_sizes = set(args.sizes) if args.sizes else None
    wanted_ops = set(args.ops) if args.ops else None

    session = KenKenSession()
    saved = skipped_filter = failed = solve_failed = processed = 0

    for puzzle_id in range(start, args.end + 1):
        try:
            processed += 1
            if processed % 10 == 0:
                print(f"[progress] id={puzzle_id} saved={saved} skipped(filter)={skipped_filter} "
                      f"invalid={failed} unsolved={solve_failed}")

            out_path = out_dir / f"{puzzle_id:06d}.json"
            if out_path.exists() and not args.overwrite:
                continue

            try:
                data = session.fetch_raw(puzzle_id)
            except PuzzleNotFound:
                failed += 1
                continue
            except requests.RequestException as e:
                print(f"[warn] network error at #{puzzle_id}: {e} -- retrying once after 5s")
                time.sleep(5)
                try:
                    data = session.fetch_raw(puzzle_id)
                except Exception as e2:
                    print(f"[warn] giving up on #{puzzle_id}: {e2}")
                    continue

            n = data["size"]
            ops = data["operations"]
            if (wanted_sizes and n not in wanted_sizes) or (wanted_ops and ops not in wanted_ops):
                skipped_filter += 1
                continue

            cages = build_cages(data)
            solution = solve(n, cages, time_limit=args.solve_timeout)
            if solution is None:
                solve_failed += 1
                print(f"[warn] could not solve #{puzzle_id} ({n}x{n}, {data['level']}) "
                      f"within {args.solve_timeout}s -- saving definition without solution")

            record = {
                "id": data["id"],
                "size": n,
                "level": data["level"],
                "operations": ops,
                "operations_desc": OP_NAMES.get(ops, ops),
                "daily": data.get("daily"),
                "u_level": data.get("u_level"),
                "cages": cages,
                "solution": solution,
                "source_url": f"{BASE}/game?puzzle_id={puzzle_id}",
            }
            out_path.write_text(json.dumps(record, indent=2))
            saved += 1
        finally:
            # Recorded even on skip/failure/filter-miss, and even if this
            # iteration raises, so a re-run never re-requests this id.
            write_progress(progress_path, puzzle_id)

    print(f"\nDone. saved={saved} skipped(filter)={skipped_filter} "
          f"invalid={failed} unsolved={solve_failed}")


def resolve_unsolved(args):
    """Re-attempt solving every saved puzzle with solution == null, using the
    cages already stored on disk -- no network requests involved."""
    out_dir = Path(args.out)
    files = sorted(out_dir.glob("*.json"))

    targets = []
    for f in files:
        d = json.loads(f.read_text())
        if d.get("solution") is None:
            targets.append((f, d))

    print(f"[resolve] {len(targets)} unsolved puzzle(s) found in {out_dir} "
          f"(timeout {args.solve_timeout}s each)")

    solved = 0
    still_unsolved = []
    for i, (f, d) in enumerate(targets, 1):
        t0 = time.monotonic()
        solution = solve(d["size"], d["cages"], time_limit=args.solve_timeout)
        dt = time.monotonic() - t0
        if solution is not None:
            d["solution"] = solution
            f.write_text(json.dumps(d, indent=2))
            solved += 1
            print(f"[resolve] ({i}/{len(targets)}) #{d['id']} solved in {dt:.1f}s")
        else:
            still_unsolved.append(d["id"])
            print(f"[resolve] ({i}/{len(targets)}) #{d['id']} still unsolved "
                  f"after {dt:.1f}s (timeout hit)")

    print(f"\n[resolve] done. solved={solved} still_unsolved={len(still_unsolved)}")
    if still_unsolved:
        print("still unsolved ids:", still_unsolved)


def fetch_missing_solutions(args):
    """Fill in solution == null puzzles by calling the site's own
    /request_solution endpoint (the same one its "Solution" button uses)
    instead of solving locally. It's stateless (just needs the puzzle id) and
    returns the authoritative grid, so this is faster and more reliable than
    --resolve-unsolved for any puzzle the local solver couldn't crack."""
    out_dir = Path(args.out)
    files = sorted(out_dir.glob("*.json"))

    targets = []
    for f in files:
        d = json.loads(f.read_text())
        if d.get("solution") is None:
            targets.append((f, d))

    print(f"[fetch-solutions] {len(targets)} unsolved puzzle(s) found in {out_dir}")

    session = KenKenSession()
    filled = 0
    failed = []
    for i, (f, d) in enumerate(targets, 1):
        try:
            solution = session.fetch_solution(d["id"])
        except Exception as e:
            print(f"[fetch-solutions] ({i}/{len(targets)}) #{d['id']} failed: {e}")
            failed.append(d["id"])
            continue
        d["solution"] = solution
        f.write_text(json.dumps(d, indent=2))
        filled += 1
        print(f"[fetch-solutions] ({i}/{len(targets)}) #{d['id']} filled")

    print(f"\n[fetch-solutions] done. filled={filled} failed={len(failed)}")
    if failed:
        print("failed ids:", failed)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--start", type=int, default=1)
    p.add_argument("--end", type=int, default=220000)
    p.add_argument("--out", default="./puzzles")
    p.add_argument("--sizes", type=int, nargs="*", default=[9],
                    help="only keep puzzles of these sizes (default: 9). Pass no value to keep all sizes.")
    p.add_argument("--ops", nargs="*", default=["adms"],
                    help="only keep puzzles with these operation codes (default: adms = +-*/). "
                         "Codes: a=+, as=+-, dm=*/, adms=+-*/, admsw=+-*/+no-op(premium). "
                         "Pass no value to keep all.")
    p.add_argument("--solve-timeout", type=float, default=90.0)
    p.add_argument("--overwrite", action="store_true")
    p.add_argument("--progress-file", default=None,
                    help="checkpoint file tracking the last id checked (default: <out>/.progress)")
    p.add_argument("--restart", action="store_true",
                    help="ignore any existing checkpoint and start over from --start")
    p.add_argument("--resolve-unsolved", action="store_true",
                    help="instead of scraping, re-attempt solving every already-saved puzzle "
                         "whose solution is null, using the cages already on disk (no network). "
                         "Combine with a higher --solve-timeout.")
    p.add_argument("--fetch-missing-solutions", action="store_true",
                    help="instead of scraping, fill in every already-saved puzzle whose solution "
                         "is null by calling the site's own /request_solution endpoint (same one "
                         "its 'Solution' button uses). Faster and more reliable than "
                         "--resolve-unsolved; prefer this first.")
    args = p.parse_args()
    if args.fetch_missing_solutions:
        fetch_missing_solutions(args)
    elif args.resolve_unsolved:
        resolve_unsolved(args)
    else:
        scrape(args)


if __name__ == "__main__":
    main()
