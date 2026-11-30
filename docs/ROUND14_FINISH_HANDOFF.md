# Round 14: the two steps left

Written 2026-11-30 for an agent picking this up cold. Round 14 (the NYU delta for PIPELINE #47,
#48 and #49) is back, merged, assembled and rebuilt on the laptop. Two steps remain, and they do not
depend on each other:

1. **Put the new finder data on the Hub** and restart the public Space onto it.
2. **Merge the round 14 branch with `main`**, so one branch holds everything.

Read `docs/BOOKSCAN_HANDOFF.md`, "Update 2026-11-30", for what was done and the numbers.

## Where things are

| What | Where |
|---|---|
| Round 14 branch | `claude/tender-planck-rcrih6`, checked out in the worktree `/Users/joshhadro/github/cde-r14fix` |
| `main` | checked out in `/Users/joshhadro/github/city-directory-extraction`. **Another session works there** and has uncommitted changes (`docs/PIPELINE.md`, untracked files). Never stash, commit, reset or discard them. |
| Data | `/Users/joshhadro/github/city-directory-extraction/data/`. The worktree's `data/` entries are symlinks into it. |
| The finder's new data | `data/space/records.parquet`, `records.words.parquet`, `records.terms.parquet`, `crosswalk.csv` (built 2026-11-30). The previous files are in `data/space/prev_2026-11-30/`. |
| Hub repo (the public Space's code) | `/Users/joshhadro/github/cde-split/city-directory-hub` |

## Rules for both steps

- Do not push anything to GitHub. Do not upload anything except what step 1 names.
- A private example address was removed from the finder's examples on `main` (commit `8d179db`).
  It must not come back in any file, test, commit message or summary. Do not write it anywhere.
  To see which strings were removed, read `git show 8d179db`.
- The repo's CLAUDE.md applies: never change an expected value or loosen an assert to make a
  self-test pass.
- If something does not match what this file says, stop and ask hadro.

## Step 1: the finder data to the Hub, then restart the Space

hadro asked for this on 2026-11-30. It changes what the public finder shows.

**Only the data changes.** The public Space `NYUEngelberg/nyc-directory-address-and-resident-finder`
runs hub commit `0b15629` (Space commit `f84d787`). The hub's `main` is ahead of it: deploying it
would turn on the MCP server, which hadro has not approved yet. Do not upload any Space code.

1. **Check the local build.**
   ```bash
   cd /Users/joshhadro/github/cde-split/city-directory-hub
   uv run --with duckdb==2.0.0 python space/known_answers.py /Users/joshhadro/github/city-directory-extraction/data/space/records.parquet
   ```
   It must say `8/8 known answers hold`. Note the sha256 of the four files in `data/space/`.
2. **Look at the dataset before changing it.** On `NYUEngelberg/nyc-directory-finder-data`,
   list its commits and files. The latest commit should be `7bc69b2`, from 2026-11-25. Note
   whether `crosswalk.csv` is there. The token is `hf_token` in
   `/Users/joshhadro/github/city-directory-extraction/.env`. It has write access to NYUEngelberg
   only. Read it in Python and never print it. The default `hf` login gets a 403.
3. **Upload** with `HfApi(token=...).upload_folder(folder_path=<main checkout>/data/space,
   repo_id="NYUEngelberg/nyc-directory-finder-data", repo_type="dataset", allow_patterns=[...])`.
   - Upload the three Parquets, plus `crosswalk.csv` if the dataset already holds it.
   - Do not upload `prev_*/`.
   - Do not use `hf upload`: it answers 402.
   - Commit message: `Round 14: 15,022,096 lines from 148 volumes, usable 13,932,651`.
4. **Check the upload.** Each file's sha256 on the Hub (LFS) must equal the local one.
5. **Restart the Space.** Call `HfApi(token=...).restart_space("NYUEngelberg/nyc-directory-address-and-resident-finder")`.
   Wait for the stage `RUNNING`, then confirm its repo commit is still `f84d787`.
6. **Check the live Space.** Search `234 Water st` with Brooklyn included.
   - It should list Lain 1858's `Fitzgerald William, laborer, h. 234 Water`
     (`micro_IABROOKLYN_0039:142:73`).
   - The old data read that line as `Fitzgerald William, taborer, hy 284 Weiter ae 4`, so the old
     data does not list it under this address.
   - Then try two of the known answers in `space/known_answers.py`, for example `45 Fulton`.
7. **Record it.**
   - In this branch's `docs/BOOKSCAN_HANDOFF.md`, replace the "Update 2026-11-30" paragraph's
     NOT DONE line with the dataset commit and what you checked.
   - Add one line under PIPELINE #49's "Round 14 back".
   - Commit both in the worktree. Do not push.

**Also, in the hub repo (do not push):** `releases/v1.toml` still names the old roots under
`roots` and `[tiers]`. They are now:
- `data/volumes_books_first_clean_v3`: "book scan"
- `data/volumes_books_damaged_v7`: "book scan, damaged OCR layer"
- `data/volumes_reocr_v3`: "microfilm"

The January export filters records by these, so update them and commit.

Out of scope: the test Space (`hadro/cde-finder-timing`, data `hadro/cde-space-data`) keeps its
old data.

## Step 2: merge the round 14 branch with `main`

The branch has 51 commits that `main` lacks: the renumbering finder, #43-#49, round 14.
`main` has five that the branch lacks:

- `8d179db`: the example addresses.
- `9f3a101`: a README note.
- `d032118`: the duplicate-scan stamps. Already on the branch as the cherry-pick `38953cd`.
- `69ee378`: `tools/mutate.py` and the CLAUDE.md rule.
- `9766770`: the asserts in `evaluate`.

1. **Merge in the worktree.**
   ```bash
   cd /Users/joshhadro/github/cde-r14fix && git merge main
   ```
   Expect four conflicts.
2. **The survey sidecar.** Resolve `data_prep/survey/ia_brooklynnewyorkc19123broo.json`.
   - Both sides made the same stamp, so take the branch's version (`git checkout --ours`).
   - Then check two things: `survey_status` is `duplicate-of:brooklynnewyor1912p3broo`, and
     `run_set.role` is `duplicate`.
3. **The finder files.** Resolve `browse/find_address.py`, `space/app.py` and `space/README.md`.
   - The branch rewrote the finder's wording and added features from 2026-11-15 to 2026-11-26.
     `8d179db` swapped example addresses in some of the same lines.
   - Keep the branch's version, then apply each substitution from `8d179db` to it. Where the
     branch added asserts and `main`'s side is empty (`find_address.py`, #44's telephone asserts),
     keep them.
   - When done, every string that `8d179db` removed must be absent from the tree. Check each one
     with `git grep -F`.
4. **Read the auto-merged files.** Check that `docs/PIPELINE.md`, `README.md` and `browse/README.md`
   read right. Both sides edited them.
5. **Test.**
   - Run `python3 tools/mutate.py`: every self-test must pass. A failure is a finding: show it to
     hadro, and don't edit the expected value.
   - The known-answers check lives only in the hub repo, and the data did not change, so it
     needs no re-run here.
6. **Commit the merge** in the worktree.
7. **Move `main` to the merge.** This waits on the other session.
   - Ask hadro when that session has committed its work.
   - Then, in the main checkout:
     ```bash
     git merge --ff-only claude/tender-planck-rcrih6
     ```
   - If `main` moved in the meantime, merge it into the branch again first.
   - Do not touch that checkout's uncommitted files.
8. **Remove the worktree**, with hadro's OK and only after `main` holds the merge.
   - First delete the worktree's symlinks, so nothing can follow them into the real data:
     ```bash
     find /Users/joshhadro/github/cde-r14fix/data /Users/joshhadro/github/cde-r14fix/data_prep/names -maxdepth 1 -type l -delete
     ```
   - Then `git worktree remove --force /Users/joshhadro/github/cde-r14fix`.

**Known side effects:**
- browse.db was rebuilt from the worktree, so its `source_file` values are absolute paths. The
  next `python3 browse/build_db.py` from the main checkout reloads every file, which takes about
  40 minutes and gives the same rows. Nothing needs doing.
- `results/role_seed.py` and `results/usable_vs_entry_labels_1906BPL.py` name the old roots. They
  are dated measurements; leave them.
