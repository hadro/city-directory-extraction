# Round 14: a small 4B delta over all three re-OCR'd tiers

city-directory-extraction, for NYU Torch, 2026-11-29. Code at commit 34c6a1b. This file is the
copy to work from; the same steps are on the runbook page, under "Round 14".

## Reply to round 13

Thank you. The package's sha256 matched, and so did all 15 predictions, by SHA-1 and by line
count (287,920 lines).

- **They are merged.** The predictions went into all three re-OCR'd tiers. Together with fixes on
  our side, the tiers now hold 15.78 million lines and 14.38 million usable records.
- **Speed.** The logs show 9.77 rows a second on the L40S, against 12.31 in round 12. We don't know
  why, and the answers are right, so there is nothing to do. If you know of anything different
  about those nodes, we would like to hear it.

## What round 14 is

| Step | Where | Size |
|---|---|---|
| 1. Clear round 13's delta, then ship and unpack | laptop, then login node | 2.9 MB |
| 2. The 4B over the delta | GPU, any card, 5 tasks | ~2 GPU-hours |
| 3. Send the predictions back | login node | ~13 MB |

**Why another delta.** We made two more fixes to how the re-OCR'd pages are turned into lines:

- **Glued entries.** The step that joins a long entry's second line onto its first was also
  gluing the next person's entry on, about 23,000 times. This happened mostly under entries that
  begin with a ditto dash.
- **The 39 microfilm volumes.** They now get the import fixes that the book scans got in round
  13, with a guard against specks on the film. Before sending, we found that on the film the
  joining step was still gluing about 1,000 pairs of consecutive people into one line, where the
  position of a line had been misread. That is fixed too.

We already have predictions for 15.72 million of the 15.81 million lines. This job reads only the
81,399 lines that are new, in 5 tasks. It uses the same directory as round 13, `data/volumes_delta/`.

## Steps

### 1. Clear round 13's delta, then ship and unpack (laptop, then login node)

We have round 13's predictions, so its directory can go. Please delete it before unpacking. The
new package uses the same path, and leftover round 13 files would sit beside the new ones.

```bash
cd /scratch/$USER/city-directory-extraction
rm -rf data/volumes_delta
```

```bash
scp cde-round14.tar.gz <netid>@<torch-login-host>:/scratch/<netid>/
```

The package is 2.9 MB, sha256 `51c7574c539d0f836f5ec41182be8d4b8b0df1d0e72ba634543bd9a657f0cfe1`.
It holds only `data/volumes_delta/`: 5 chunks under `delta/`, plus `tasks.txt`, `manifest.json`
and `staging.json`. No scripts change. Round 13's `hpc/35_volumes.sbatch`, the one that reads
`VOL`, is still the one to use.

```bash
cd /scratch/$USER/city-directory-extraction
tar xzf ../cde-round14.tar.gz
cat data/volumes_delta/tasks.txt                          # 5 lines, delta/chunk_000 .. 004
grep -E '"(code_at|lines|tasks)"' data/volumes_delta/staging.json   # 34c6a1b-dirty, 81399, 5
```

### 2. Run the 5 tasks (GPU, any card, ~26 minutes each; the last one ~2 minutes)

This is round 13's line with the array size changed:

```bash
export GPU_TYPE=l40s
source hpc/env.sh
sbatch $(slurm_gpu_args) \
    --export=ALL,VOL=$DATA/volumes_delta,TASK_OFFSET=0,VENV=$PROJECT/venv-kernels,BATCH=64,MODEL_SIZE=4B,MODEL_ID=Qwen/Qwen3.5-4B \
    --array=0-4 hpc/35_volumes.sbatch
```

Each log should say `loaded Qwen/Qwen3.5-4B`. The predictions land beside their chunks, as
`data/volumes_delta/delta/chunk_NNN.preds_4b-100k.txt`.

### 3. Send the predictions back (login node)

```bash
python3 - <<'EOF' > delta-4b.list
import json
for v in json.load(open('data/volumes_delta/manifest.json')).values():
    for c in v['chunks']:
        p = 'data/volumes_delta/' + c['path'][:-len('.jsonl')] + '.preds_4b-100k.txt'
        print(p); print(p + '.sha1')
EOF
ls logs/vol-<jobid>_*.out >> delta-4b.list
tar cf delta-4b-preds-round14.tar -T delta-4b.list
```

Expect 5 prediction files, their 5 `.sha1` files and 5 logs.

## If something goes wrong

| Where | Message | What to do |
|---|---|---|
| Unpack | `tasks.txt` lists 15 lines | Round 13's directory was still there. Delete `data/volumes_delta` and unpack again. |
| 4B | `no data/volumes_delta/tasks.txt` | `VOL` did not reach the job. Check `$DATA` is set (`source hpc/env.sh`). |
| 4B | `no task N in tasks.txt` | The array went past 4. |
| 4B | `stale or partial predictions ... redoing` | Expected only after a preemption. Re-submit that index. |
