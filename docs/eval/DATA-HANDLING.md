# Client data handling

The ~100 client drawings and inspection sheets (and everything derived from
them) are confidential. Two hard rules:

1. **No AI model reads them.** Not Claude Code, not a subagent, not a shell
   command an agent issues. The *offline* Qwen VLM inside the container is the
   one exception — that is the product doing its job on the GPU box.
2. **They never enter git.** Not the originals, not gold records, not
   prediction dumps, not un-redacted reports.

Everything below is enforced mechanically and verified, not by convention.

## Where the data lives

Outside the repository, under one protected root:

```
<protected-root>/              # e.g. ~/sindri-client-data — NOT in any git tree
├── incoming/                  # exactly as delivered, never modified
│   ├── <clean drawings>/      # "Orginalzeichnungen"
│   ├── <ballooned drawings>/  # "Gestempelte Zeichnungen"
│   ├── <inspection sheets>/   # "Berichte"
│   └── INFO.txt
├── corpus/                    # harness-facing view — symlinks, no copies
│   ├── originals/             # predict --pdfs   (what production sees)
│   ├── stamped/               # ingest  --pdfs   (gold balloon positions)
│   └── excel/                 # ingest  --excel  (gold values)
├── gold/                      # ingest  --out    (*.gold.json + id map)
├── runs/<config-name>/        # predict --out    (*.pred.json + _work/ renders)
├── reports/                   # score   --out    (*.report.json)
└── meta/                      # splits.json, variants.txt, notes
```

Because the root sits outside every git working tree, a git leak is
structurally impossible rather than merely blocked.

Build `corpus/` with `./setup_client_data.py` (repo root). It symlinks rather
than copies, so the delivery stays pristine, and prints only counts and
stem-overlap statistics — never filenames.

**Why this shape — three hard constraints from the code:**

1. **Flat directories.** Every CLI glob is non-recursive (`Path(dir).glob("*.pdf")`),
   so nested per-drawing folders are invisible.
2. **Stems must match across all three folders.** `ingest` pairs a drawing with
   its sheet by `p.stem`, and `score` joins a prediction to its gold by the same
   stem. `T1025300_B.pdf` + `T1025300_B.xlsx` works; `T1025300_B_gestempelt.pdf`
   does not.
3. **Lowercase extensions.** The globs are case-sensitive: a `.PDF` file is
   silently skipped. The setup script normalizes this in the symlink name.

> **The delivery is better than the plan assumed:** clean *and* ballooned copies
> of each drawing were supplied, so `predict` runs on `corpus/originals` —
> exactly what production sees — while gold balloon positions come from
> `corpus/stamped`. No balloon-stripping needed, and no risk of the model
> reading the client's own balloons as if they were callouts.

### What must NOT be committed (amends the Rung-0 plan)

The plan predates the decision to treat part numbers as confidential. Three
artifacts it wanted in git contain them:

| Artifact | Plan said | Do instead |
|---|---|---|
| `splits.json` | commit to `docs/eval/` | keep at `<root>/meta/splits.json` |
| `variants.txt` | repo | `<root>/meta/variants.txt` |
| `baseline-report.json` | commit stripped report | commit `docs/eval/baseline-summary.json` from `runner summary` |

Freezing the split is still guaranteed without committing it: every report and
summary embeds `splits_hash`, and `compare` refuses runs whose hashes differ.

`docs/eval/weights.json` (four review-cost numbers) carries no client data and
should be committed — it is part of the comparability contract.

Note `runs/<name>/_work/<doc>/page.png` holds full-resolution renders of the
drawings. That is why `runs/` belongs under the protected root, not in `/tmp`.

### INFO.txt

Anything inside the root is unreadable by an agent, `.txt` included. If you want
Claude to read the delivery notes, keep a copy outside the root (e.g.
`~/sindri-delivery-notes.txt`) or paste the contents into the session.

## Registering the root (the one manual step)

Add the absolute path to `~/.claude/sindri-protected-paths`, one per line:

```
/home/clemi/sindri-client-data
```

That file is read by the guard on every tool call. Nothing else needs changing.

## Layer 1 — the agent guard (PreToolUse hook)

`~/.claude/hooks/sindri-guard.py`, registered in `~/.claude/settings.json`, so
it applies to **every session, project, worktree and subagent** on this machine.

It denies:

| Vector | Example |
|---|---|
| Direct read | `cat <root>/x.pdf`, `Read(<root>/a.xlsx)` |
| Scripted read | `python3 -c "print(open('<root>/a.xlsx','rb').read())"` |
| Copy into repo | `cp -r <root>/pdfs .` |
| Listing / searching | `Glob`, `Grep`, `ls <root>` |
| Indirection | `bash leak.sh` where the *script* reaches into the root |
| Extraction tools | `pdftotext`, `libreoffice`, `tesseract`, … anywhere |
| File types anywhere | `*.pdf`, `*.xlsx/xls/xlsm/xlsb/ods/csv`, `*.gold.json`, `*.pred.json`, `*.report.json`, `doc_id_map*` |
| Handing the path to a subagent | `Agent(prompt="inspect <root>")` |

It fails **closed**: if the guard itself errors on a payload that mentions
protected data, the call is denied.

The single sanctioned exception is the reviewed CLI, whose stdout is
aggregate-only by construction:

```
python -m app.eval.runner <probe|headers|ingest|split|predict|score|compare|summary> ...
```

Chained or piped variants (`… && cat`, `… | head`) are **not** sanctioned —
that would smuggle a second command past the check.

Why a hook rather than `permissions.deny`: this machine allows
`Bash(python3 *)`. Permission rules match command *prefixes*, so an allowed
`python3 -c …` could read anything. Only a hook sees the whole command.

Re-verify at any time:

```bash
bash <scratch>/test-guard.sh     # 29 cases: attack vectors + normal work
```

## Layer 2 — git

* `.git/hooks/pre-commit` (via `core.hooksPath`, so **all** worktrees) rejects:
  newly added drawing/spreadsheet/gold/dump/report files, any staged path
  resolving inside a protected root, and any staged JSON whose *content*
  carries extracted values (`field_errors`, `raw_text`, `characteristics`,
  `position_pt`, `upper_tol`, `lower_tol`).
* `.gitignore` blocks the same patterns as a second line of defence.
* Deliberate, reviewed exception: `SINDRI_ALLOW_DATA_COMMIT=1 git commit …`

Already-tracked files (`tests/fixtures/sample.pdf`) still work — this guards
new leaks, not existing history.

## Layer 3 — anonymized, value-free output

Part numbers are short and guessable, so hashes are **salted**; the salt lives
at `~/.claude/sindri-doc-salt` (mode 0600, outside the repo).

* Every human-readable CLI line shows `a1b2c3d4` instead of `T1025300_B`.
  `--show-ids` opts back in — **for a human terminal only, never for an agent.**
* `ingest` writes `gold/doc_id_map.json` (hash → real id) so a human can trace
  a finding back to a drawing. Gitignored and blocked by the pre-commit hook.
* A `RunReport` embeds client values: `doc_scores[].pairs[].field_errors`
  spells out gold vs predicted (`"nominal: '6,5'!='5,5'"`). **Never read a
  report directly.** Use:

  ```bash
  python -m app.eval.runner summary <report.json>
  ```

  which emits aggregate metrics, taxonomy, config fingerprint and hashed
  worst-doc ids — safe to show an agent, commit, or paste into a ticket.

## Corpus-scale inspection commands

A 100-document corpus must never be inspected one line per file — that is both
expensive and a needless exposure. Every inspection command aggregates:

| Command | Answers |
|---|---|
| `probe <dir> --summary` | page counts, balloon coverage, annotations, raster vs vector |
| `probe <dir> --shapes` | calibration: digit-word counts, outline primitives, size buckets |
| `headers <dir> --summary` | how many distinct sheet layouts, where each header row sits |
| `headers <dir> --captions` | strings shared across many workbooks (slow: re-reads every file) |
| `ingest ... --summary` | join aggregates: balloons vs rows, and which side each shortfall is on |
| `ingest ... --cv` | read balloons off the rendered page where the text layer cannot |
| `summary <report.json>` | the only sanctioned way to look at a scored run |

`--captions` is safe by construction: it reports only strings appearing in many
*different* workbooks. A caption repeats; a measured value does not. Numerics
are dropped outright. This is what identified the bilingual header cells.

## What an agent may see

Allowed: file counts, join rates, balloon-count statistics, Excel column
captions, taxonomy histograms, review-cost/recall/escaped-rate metrics,
bootstrap CIs, hashed doc ids.

Never: drawing images, cell values, nominals/tolerances, raw VLM
transcriptions, real part numbers.

## Client feedback (2026-11-26)

The client returned marked-up copies of OUR exported ballooned drawings plus
their edited copies of OUR Excel export. By the operator's decision:

* The **workbooks** live in the repo's git-ignored `feedback/` and MAY enter
  agent context: they are our export plus the client's yellow fills and
  column-G remarks. The Bash guard still denies any command naming a
  spreadsheet, so the operator dumps them (`!` in the session) when needed.
* The **marked-up PDFs** are client drawings and live in the protected root's
  `feedback/pdf/`. Only the operator runs `read_feedback.py` on them.
* Its output, `feedback/out/<part>.marks.json` and `<part>.table.md`, MAY enter
  agent context. It holds the client's red remark text, our blue balloon
  numbers and our exported values only: `app/feedback/extract.py` keeps red and
  blue spans and nothing else, and `tests/feedback/test_report.py` asserts that
  drawing text in any other colour never reaches it. Never commit it;
  `tests/feedback/test_hygiene.py` asserts `feedback/` is ignored.
* The tool reads only the workbook's `Inspection` sheet (or the first sheet when
  there is none) and records which one in the checks. Its `yellow` column means
  "client-filled": any solid fill, since our export applies none.
* **Red drawing text** is filtered only when the part's original drawing is
  found (`--originals`, default the root's `corpus/originals`): red spans that
  match one on the original are dropped and counted. With no original the
  checks say `red_text_unverified`, which is a PROBLEM (the run exits 1), and
  the terminal line says `unverified`: the output may then hold red text the
  drawing itself carries, so treat it as unclean.
* Part names appear in terminal output and in output file names, exactly as in
  the workbook names the operator already shared.
* `--out` is refused (fixed sentence, no path) inside a protected root, or
  inside the repo unless git ignores it.
* Do not quote remark text or values from `feedback/` in committed docs. Write
  findings as counts and categories, as in `docs/eval/`.

## Honest limits

* The guard stops *accidental* ingestion by a cooperating agent; it is not an
  adversarial sandbox. Anyone with shell access as this user can read the files.
* Protection keys off the registered root and the listed file types. Data
  copied elsewhere under a different extension is not covered — keep it under
  the root.
* `--show-ids` and `SINDRI_ALLOW_DATA_COMMIT=1` are deliberate human escape
  hatches. Do not use them in an agent session.
* The offline container VLM does read the drawings. That is intended, stays on
  the GPU box, and no drawing content is sent anywhere.
