# Round 15: a small 4B delta over all three re-OCR'd tiers

city-directory-extraction, for NYU Torch, 2026-12-14. Code at commit 775e70f. This file is the
copy to work from; the same steps are on the runbook page, under "Round 15".

## Reply to round 14

Thank you. The package's sha256 matched, and so did all 5 predictions, by SHA-1 and by line
count (81,399 lines).

- **They are merged.** Round 14 is in the published data: the three re-OCR'd tiers gained about
  26,000 usable records, and the address finder has served them since 30 November.
- **Speed.** Thank you for comparing the nodes. Your reading fits what we see: a delta holds only
  the lines our fixes changed, and those tend to be long. This round's lines are long by
  construction (see below), so we expect a similar rate, about 10 rows a second.

## What round 15 is

| Step | Where | Size |
|---|---|---|
| 1. Clear round 14's delta, then ship and unpack | laptop, then login node | 1.8 MB |
| 2. The 4B over the delta | GPU, any card, 3 tasks | ~1.6 GPU-hours |
| 3. Send the predictions back | login node | ~9 MB |

**Why another delta.** Two changes on our side give the model lines it has not read:

- **Long entries.** A filter cut lines much wider than a page's usual line, to drop headings and
  advertisements. On some pages it also cut real entries that ran the full width of the page.
  It now keeps a wide line that reads like an entry: 6,013 lines across the New York volumes.
- **One publisher tag.** Lain's 1859 Brooklyn directory now carries its own publisher tag
  (`lain`, not `trow`). The tag is part of every prompt, so its 50,660 lines are new prompts.

We already have predictions for 15.75 million of the 15.81 million lines. This job reads only the
56,292 lines that are new, in 3 tasks. It uses the same directory as rounds 13 and 14,
`data/volumes_delta/`.

## Steps

### 1. Clear round 14's delta, then ship and unpack (laptop, then login node)

We have round 14's predictions, so its directory can go. Please delete it before unpacking. The
new package uses the same path, and leftover round 14 files would sit beside the new ones.

```bash
cd /scratch/$USER/city-directory-extraction
rm -rf data/volumes_delta
```

```bash
scp cde-round15.tar.gz <netid>@<torch-login-host>:/scratch/<netid>/
```

The package is 1.8 MB, sha256 `fc0391b8805aa7a8fe917cccaa5954f32331010387ff6e6217021fa409441621`.
It holds only `data/volumes_delta/`: 3 chunks under `delta/`, plus `tasks.txt`, `manifest.json`
and `staging.json`. No scripts change. Round 13's `hpc/35_volumes.sbatch`, the one that reads
`VOL`, is still the one to use.

```bash
cd /scratch/$USER/city-directory-extraction
tar xzf ../cde-round15.tar.gz
cat data/volumes_delta/tasks.txt                          # 3 lines, delta/chunk_000 .. 002
grep -E '"(code_at|lines|tasks)"' data/volumes_delta/staging.json   # 775e70f-dirty, 56292, 3
```

### 2. Run the 3 tasks (GPU, any card, ~30 minutes each; the last ~25)

This is round 14's line with the array size changed:

```bash
export GPU_TYPE=l40s
source hpc/env.sh
sbatch $(slurm_gpu_args) \
    --export=ALL,VOL=$DATA/volumes_delta,TASK_OFFSET=0,VENV=$PROJECT/venv-kernels,BATCH=64,MODEL_SIZE=4B,MODEL_ID=Qwen/Qwen3.5-4B \
    --array=0-2 hpc/35_volumes.sbatch
```

As in round 14, add `USE_CONTAINER=0` if you run from the venv. Each log should say
`loaded Qwen/Qwen3.5-4B`. The predictions land beside their chunks, as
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
tar cf delta-4b-preds-round15.tar -T delta-4b.list
```

Expect 3 prediction files, their 3 `.sha1` files and 3 logs.

## If something goes wrong

| Where | Message | What to do |
|---|---|---|
| Unpack | `tasks.txt` lists 5 lines | Round 14's directory was still there. Delete `data/volumes_delta` and unpack again. |
| 4B | `no data/volumes_delta/tasks.txt` | `VOL` did not reach the job. Check `$DATA` is set (`source hpc/env.sh`). |
| 4B | `no task N in tasks.txt` | The array went past 2. |
| 4B | `stale or partial predictions ... redoing` | Expected only after a preemption. Re-submit that index. |
