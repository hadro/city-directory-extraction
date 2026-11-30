#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""
Do the self-tests notice when the code they test is broken?

    python3 tools/mutate.py                                # run every module's --self-test once
    python3 tools/mutate.py postprocess/copy_guard.py      # break it one operator at a time
    python3 tools/mutate.py browse/find_address.py -n 40   # at most 40 mutants, the same 40 each run
    python3 tools/mutate.py --self-test

A mutant swaps one operator (== for !=, and for or, < for <=, True for False, ...) inside the
functions a module's self-test reaches, then runs that self-test. A mutant the test still passes
is a SURVIVOR: a change in behaviour the test cannot see. Read each one, since some cannot change
behaviour at all. New survivors after a test edit mean the test got weaker.

Mutants run in a temporary tree of symlinks to this repo with one real file swapped in, under a
macOS sandbox that allows writes only in the temp directory, so a mutant cannot touch code or data.
Run it with a Python that has Pillow (the directory-pipeline venv) to cover the two self-tests
that need it.
"""
import argparse
import ast
import io
import random
import shutil
import subprocess
import sys
import tempfile
import time
import tokenize
import warnings
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SWAP = {"==": "!=", "!=": "==", "<": "<=", "<=": "<", ">": ">=", ">=": ">", "and": "or",
        "or": "and", "True": "False", "False": "True", "+": "-", "is": "is not", "in": "not in"}
ARGS = {"eval/evaluate.py": ["--gold", "data/synth_dev.jsonl"]}     # self-tests that need an input
# writes allowed only under the temp directory: not the repo, nor anything its links reach
SANDBOX = ["sandbox-exec", "-D", f"TMP={Path(tempfile.gettempdir()).resolve()}", "-p",
           '(version 1)(allow default)(deny file-write*)'
           '(allow file-write* (subpath (param "TMP")) (literal "/dev/null"))']
TOY = '''\
def f(x):
    return "é" == x or x > 1 and any(x == y for y in (2, 3))

def g(x):
    return k(x) < 1

def k(x):
    return x + 1

def h(x):
    return x != 1

def self_test():
    def check(a, b):
        assert a == b
    check(f(2), True)

def main(args):
    if args.self_test:
        return self_test() or g(0)
    return h(args.n) and True
'''


def run(cmd, cwd, timeout=180):
    """(exit code or "timeout", seconds taken, last line of output)."""
    t = time.time()
    try:
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, errors="replace",
                           timeout=timeout)
        rc, out = r.returncode, (r.stdout + r.stderr).strip()
    except subprocess.TimeoutExpired:
        rc, out = "timeout", ""
    return rc, time.time() - t, (out.splitlines() or [""])[-1][:100]


def baseline():
    files = subprocess.run(["git", "grep", "-l", "--", "--self-test", "--", "*.py"], cwd=REPO,
                           capture_output=True, text=True, check=True).stdout.split()
    failed = []
    for f in files:
        rc, dt, last = run([sys.executable, f, "--self-test", *ARGS.get(f, [])], REPO)
        print(f"{'ok  ' if rc == 0 else 'FAIL'} {dt:6.1f}s {f:44s} {last}", flush=True)
        if rc != 0:
            failed.append(f)
    print(f"\n{len(files) - len(failed)}/{len(files)} pass"
          + (", failed: " + ", ".join(failed) if failed else ""))
    return 1 if failed else 0


def shadow(rel):
    """A temporary tree of symlinks to the repo in which `rel` alone is a real, writable file."""
    root = Path(tempfile.mkdtemp(prefix="mutate_"))
    src, dst = REPO, root
    for part in rel.parts:
        for e in src.iterdir():
            if e.name != part:
                (dst / e.name).symlink_to(e)
        src, dst = src / part, dst / part
        if src.is_dir():
            dst.mkdir()
    return root, dst


def targets(src):
    """Lines of the module-level functions a self-test reaches by name, less the test's own lines.
    A self-test is a function named *self_test*, or the body of an `if args.self_test:` block."""
    tree = ast.parse(src)
    fns = {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    tests = [[n] for name, n in fns.items() if "self_test" in name]
    tests += [n.body for n in ast.walk(tree) if isinstance(n, ast.If)
              and isinstance(n.test, ast.Attribute) and n.test.attr == "self_test"]
    todo, reached = [s for body in tests for s in body], set()
    while todo:
        for c in ast.walk(todo.pop()):
            if isinstance(c, ast.Name) and c.id in fns and c.id not in reached:
                reached.add(c.id)
                todo.append(fns[c.id])
    lines = {i for name in reached for i in range(fns[name].lineno, fns[name].end_lineno + 1)}
    return lines - {i for body in tests for i in range(body[0].lineno, body[-1].end_lineno + 1)}


def apply(src, m):
    row, col, old, new = m
    rows = src.split("\n")
    rows[row - 1] = rows[row - 1][:col] + new + rows[row - 1][col + len(old):]
    return "\n".join(rows)


def mutants(src, lines):
    """Every one-operator change on `lines` that still compiles, as (row, col, old, new)."""
    rows, out = src.split("\n"), []
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")            # the source's own SyntaxWarnings, once a mutant
        for t in tokenize.generate_tokens(io.StringIO(src).readline):
            (row, col), old = t.start, t.string
            if (row not in lines or t.type not in (tokenize.OP, tokenize.NAME) or old not in SWAP
                    or rows[row - 1][col:col + len(old)] != old):
                continue
            m = (row, col, old, SWAP[old])
            try:
                compile(apply(src, m), "<mutant>", "exec")
            except SyntaxError:                    # `for y not in`, `is not not`: not a program
                continue
            out.append(m)
    return out


def mutate(name, n):
    if not shutil.which("sandbox-exec"):
        # shortcut: the write guard is macOS-only; on Linux, run the mutants under bubblewrap
        sys.exit("mutating needs macOS sandbox-exec: without it a mutant could write through "
                 "the links into data/")
    path = Path(name).resolve()
    if REPO not in path.parents or not path.is_file():
        sys.exit(f"{name}: not a file in {REPO}")
    rel = path.relative_to(REPO)
    src = path.read_text(encoding="utf-8")
    ms = mutants(src, targets(src))
    if not ms:
        print(f"{rel}: no self-test reaches a function here; nothing to mutate")
        return
    random.Random(0).shuffle(ms)                   # a fixed order, so -n takes the same mutants
    ms = ms[:n] if n else ms
    root, copy = shadow(rel)
    cmd = SANDBOX + [sys.executable, str(copy), "--self-test", *ARGS.get(rel.as_posix(), [])]
    try:
        copy.write_text(src, encoding="utf-8")
        rc, dt, last = run(cmd, root)
        if rc != 0:
            print(f"{rel}: the self-test fails before any change ({last}); skipped")
            return
        survivors = []
        for m in ms:
            copy.write_text(apply(src, m), encoding="utf-8")
            if run(cmd, root, timeout=max(30, 10 * dt))[0] == 0:
                survivors.append(m)
    finally:
        shutil.rmtree(root)
    print(f"\n{rel}: {len(ms) - len(survivors)}/{len(ms)} mutants caught ({dt:.1f}s a run)",
          flush=True)
    rows = src.split("\n")
    for row, _, old, new in sorted(survivors):
        print(f"  SURVIVED line {row}: `{old}` -> `{new}`   {rows[row - 1].strip()[:90]}")


def self_test():
    ms = mutants(TOY, targets(TOY))
    assert [(old, new) for _, _, old, new in ms] == [
        ("==", "!="), ("or", "and"), (">", ">="), ("and", "or"), ("==", "!="),  # f: the test's
        ("<", "<="), ("+", "-")], ms               # g: the `if args.self_test:` block's; k: g's
    # not h (it runs outside the test), not the test's own lines, not `for y not in`
    assert apply(TOY, ms[2]).split("\n")[1] == \
        '    return "é" == x or x >= 1 and any(x == y for y in (2, 3))', "columns past an é"
    here = Path(__file__).resolve().relative_to(REPO)
    linked = next(p.name for p in sorted(REPO.iterdir())
                  if p.is_dir() and p.name[0] != "." and p.name != here.parts[0])
    probe = REPO / linked / ".mutate_probe"
    root, copy = shadow(here)
    try:
        assert (root / linked).is_symlink() and not copy.parent.is_symlink() and not copy.exists()
        copy.write_text("x", encoding="utf-8")
        assert Path(__file__).read_text(encoding="utf-8") != "x", "the copy is not the repo's file"
        if shutil.which("sandbox-exec"):
            assert run(SANDBOX + ["/usr/bin/touch", str(root / "ok")], root)[0] == 0, "sandbox runs"
            run(SANDBOX + ["/usr/bin/touch", str(root / linked / probe.name)], root)
            assert not probe.exists(), "a mutant cannot write through the links into the repo"
    finally:
        probe.unlink(missing_ok=True)
        shutil.rmtree(root)
    assert (REPO / linked).is_dir() and Path(__file__).exists(), "removing the tree kept the repo"
    print("self-test ok" if shutil.which("sandbox-exec")
          else "self-test ok (no sandbox-exec here, so mutating is refused)")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="*", help="modules to break; none runs every --self-test once")
    ap.add_argument("-n", type=int, default=0, help="at most N mutants a file (default: all)")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        self_test()
        return 0
    if not a.files:
        return baseline()
    for f in a.files:
        mutate(f, a.n)
    return 0


if __name__ == "__main__":
    sys.exit(main())
