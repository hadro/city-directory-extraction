# Building the one-page IA demo: start here

**Written 2026-12-15, for the agent that builds the demo.** The design is
`docs/IA_PAGE_DEMO_PLAN.md`; this page says where to start, what is decided, what needs hadro, and
the rules that bite. Nothing is built yet.

## 1. Read first

1. This page.
2. `docs/IA_PAGE_DEMO_PLAN.md`. The working parts are sections 4 (each request, step by step),
   7 (where code lives), 8 (tests and the acceptance bars) and 10 (build order). Appendix D says
   why parts differ from the review.
3. `cde-split/NOTES_AFTER_WEEK1.md`, sections 1 (porting), 5 (tests) and 6 (git), before touching
   any release repo.
4. `cde-split/HANDOFF_2026-12-15.md`, for the release's state: round 15, PIPELINE #51, fixes 6–9.

`docs/IA_PAGE_DEMO_REVIEW.md` is background only; the plan has already taken it in.

## 2. Decided by hadro on 2026-12-15 (don't reopen)

- The Space is private, in hadro's personal account (its second free ZeroGPU slot).
- The adapter stays private there: mount `hadro/cde-4b-100k`; check its SHA-256 at start-up.
- Nothing is public before the release, about 8 January 2027.
- The demo never reads a held-out gold page. Held-out leaves may be unseen context in another
  page's window.
- The three pipeline changes (plan section 7) go into the release **before** it ships.
- The acceptance bars are the table in plan section 8. Revise them only with evidence, and tell
  hadro.

## 3. Order of work

**First: track P, the pipeline changes. It has a deadline: the release, about 8 January 2027, with
the holidays in between.** Plan section 10.

- **P1. Page-level `banner` rule in `sweep`** (lab `data_prep/ia_volume_to_jsonl.py`, release
  `cdpipeline/ingest/ia_volume_to_jsonl.py`). Not blocked. A sketch:
  - Add a keyword such as `banner_scope="volume"` (today's rule, the default) or `"leaf"`.
  - In the leaf loop, note each leaf on which `page_raw` cut lines across a gutter (watch
    `stats["split_leaves"]` before and after the call).
  - With `"leaf"`, at the end drop the held wide lines only on those leaves. Count the leaves in a
    new stats key, and leave `banner_rescue_off` meaning what it means now.
  - Self-test: extend `_banner_checks` (lab :2518, release :2616; its `gated(50)`/`gated(51)`
    cases are the model) with the plan's 11-leaf case. Use the real `Passiglia Jos barber h 708
    DeKalb av` line quoted in the `geom_reject` docstring.
- **P2. `assemble(..., doc=, folios=)` and `dropped_headers` taking rows** (lab
  `postprocess/assemble_records.py`, release `cdpipeline/postprocess/assemble_records.py`).
  **Ask hadro for the order first.** Three changes meet in this file:
  - PIPELINE #51 (model-only twins), committed on 2026-12-15: lab `29de2a5`, and release branch
    `fix51-model-only-twins` (`f61690e`), not merged to the release's `main` that day.
  - Release fix 6 (stable record ids), not started.
  - P2, which builds on #51.
- **P3. The no-change check, then the port.**
  - With the new options off, one release volume's lines and records must come out byte-identical
    before and after.
  - Then port by NOTES_AFTER_WEEK1 section 1. The release copies of both files are **ahead** of
    the lab (rewired imports, longer docs; the ingest differed on 352 lines on 2026-12-15): merge
    the lab patch into them, never copy the lab file over.
  - Then `python3 tools/check_manifest.py --record ...` from `cde-split`, and ask before pushing.

**Alongside P1: milestone 0**, the four one-hour measurements M1–M4 (plan section 10). Write the
results into plan sections 4.4, 4.5 and 5.

**Then the demo:**
- Milestone 1: link to leaf, offline.
- Milestone 1.5: the GPU smoke test. It needs hadro's OK to create the Space.
- Milestones 2–7, as plan section 10 lays them out. Milestones 2 and 3 use the track P options
  rather than build them.

## 4. What needs hadro (ask; don't assume)

- **The order of P2, the #51 merge and release fix 6** in `assemble_records.py`.
- **Creating the private Space** for milestone 1.5. It takes the account's last free ZeroGPU slot
  (`hadro/cde-finder-timing` has the other). Suggest a name, e.g. `hadro/cde-ia-page-demo`. The
  machine's default `hf` login (OAuth, personal) can create and push it, and can set the two read-only
  volumes (`hadro/cde-4b-100k`, `hadro/cde-space-data`). The repo's `.env` token cannot: it writes
  only to NYUEngelberg.
- **Sending the NYU job** for milestone 4's parity run. Write the runbook as
  `hpc/runbooks/<name>.md`, as for the rounds.
- **Every push.** The lab repo is **public**: pushing demo code or these docs there publishes
  them. The release repos are private until January.
- **The other-city gold labels.** Milestone 7's other-city score waits on them; labelling is not
  this work.

## 5. Rules that bite here

- **Tests** (lab `CLAUDE.md`):
  - every self-test case comes from a real corpus line or page;
  - never change an expected value or loosen an assert to pass;
  - run `python3 tools/mutate.py <file>` before and after every change, and answer each survivor
    with a case or a one-line reason.

  Use `/Users/joshhadro/github/directory-pipeline/.venv/bin/python`, which has Pillow.
- **The plan's line numbers are the release pipeline's** (`d05732f`). The lab's files are laid out
  differently: find functions by name. For example, `sweep` is at lab :1719 and release :1829, and
  `assemble` at lab :564 (after #51) and release :458 (before it).
- **New lab files need a `cde-split/MANIFEST.tsv` row,** appended by hand. Never re-run
  `tools/make_manifest.py`: it drops the hand-added rows.
- **Leave other people's files alone.** On 2026-12-15 the lab's uncommitted files that are not
  this work's were `CLAUDE.md`, `NYC Directories Project Assets.zip` and `rsync.log`. Never commit
  them.
- **Other sessions work in these checkouts.** On 2026-12-15 one had `cde-split/city-directory-pipeline`
  on branch `fix51-model-only-twins`. Check the branch and `git status` before editing any release
  checkout, and use a worktree for your own branch.
- **Don't edit the hub** (`cde-split/city-directory-hub`). Another session works there. The
  demo app lives in the lab's `demo/` until January.
- **Gradio's reserved query keys** (`page`, `deep_link`, `view`, `ui`, `__theme`, `__sign`) must not
  be used: `?page=3` takes the whole app down (plan section 3).
- **Disk:** 24 GB free on 2026-12-15 (98% full). Whole hOCR files reach 1.5 GB, and the demo's
  fetch must never download one by accident (plan 4.4).
- **Commit only when hadro asks.** These three docs are uncommitted. An agent working in a git
  worktree will not see them until they are committed, or copied in.

## 6. Where things are

| What | Where |
|---|---|
| The plan, its review, this page | lab `docs/IA_PAGE_DEMO_PLAN.md`, `docs/IA_PAGE_DEMO_REVIEW.md`, `docs/IA_PAGE_DEMO_HANDOFF.md` (lab-only rows in `MANIFEST.tsv`) |
| The research scripts and outputs behind plan section 5 | lab `data/ia_page_demo_research/` (git-ignored; README inside) |
| Survey sidecars (the settings file's source) | lab `data_prep/survey/ia_<id>.json`; release `nyc/survey/` |
| IA word dumps, for offline whole-volume runs | lab `data/survey_ocr/<id>_words.ia.jsonl.gz` (153 files), read through `survey_harvest.WordDump` |
| Saved production predictions | lab `data/volumes*/<id>/chunk_*.jsonl`; which folders the current records came from is in `docs/BOOKSCAN_HANDOFF.md` |
| Model pins and kernel-test predictions | lab `data/kernel_test/` (`out/venv-kernels.freeze.txt`) |
| The adapter | private `hadro/cde-4b-100k` at revision `43320551`; its SHA-256 is in `cde-split/build/v1/export.json` |
| Published records for the side-by-side panel | private `hadro/cde-space-data`; check it equals `NYUEngelberg/nyc-directory-finder-data` |
| Other-city gold editors and `abbyy_to_hocr.py` | lab worktree `.claude/worktrees/gold-other-cities` (branch `gold-other-cities`, not merged) |
| Release state and porting rules | `cde-split/HANDOFF_2026-12-15.md`, `cde-split/NOTES_AFTER_WEEK1.md` |
| ZeroGPU behaviour not in the docs | the `spaces` 0.46.0 source on PyPI (`zero/client.py`, `zero/decorator.py`; plan 4.7) |

## 7. When you stop

Update the plan's sections as milestones finish: measured numbers replace estimates, with the date
and how they were measured. Then update this page's section 3, so the next agent knows where to
pick up.
