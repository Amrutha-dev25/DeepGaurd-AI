# Tool manifests, approval and the gate

Step A3 of the new investigation system: `backend/app/tools/`. It decides **which** tools may run. How they run is described in [TOOL_RUNNER.md](TOOL_RUNNER.md).

**A tool works only after you approved it.** The code of the six tools of step A4 is here (see [FORENSIC_TOOLS.md](FORENSIC_TOOLS.md)), but `tools.lock` was delivered empty. There is no agent and no investigation loop. No API route uses this.

## The rule

A tool runs only if all of this is true at that moment:

1. A person approved exactly this version, in `tools.lock`.
2. None of its files has changed since then.
3. The request fits the tool's manifest.

The agent will be able to *ask* for a tool. It cannot add, change, approve or enable one. There is no API route for that, and the app never imports the approval command. Tests check both.

## A tool

```
app/tools/builtin/scan_timeline/
├── tool.py          def run(context): ...
├── manifest.json
└── other.py         helpers, if needed. Only .py files and manifest.json may be here
```

It may import Python's library, installed packages, its own folder, and the shared project code in `app.core`, `app.media` and `app.forensics`. Any other project import is refused. The six built-in tools use only `app/media/file_parts.py`, so that few changes elsewhere end their approval.

## The manifest

Every field is required, and unknown fields are refused. See `tests/contract/sample_tools/measure_size/manifest.json` for a full example.

| Field | Rule |
|---|---|
| `id`, `version` | The folder name; three numbers, such as `1.0.0` |
| `category`, `evidence_type`, `media_types` | From fixed lists in `manifest.py`. A new value is a code change |
| `summary`, `cannot_show`, descriptions | One printable line, at most 200 characters, no hidden characters. The model will read them |
| `arguments` | `number`, `integer`, `boolean`, `choice` or `number_list`, always with limits. **There is no type for free text or a path**: code supplies the file |
| `output`, `text_output`, `artifact_types` | Everything the tool may return. Other output is not accepted as evidence |
| `permissions` | Only `network: none` and `files: case_media_read_only` exist |
| `limits` | At most 120 seconds and 2048 MB |
| `validation` | `unvalidated`, or `tested` with the name of the report for exactly this version. `tested` means measured, not reliable |
| `provenance` | Author, a licence from a fixed list, `builtin` |

Text copied from the media file loses control and invisible characters, and is cut at 500 characters.

## Approving a tool

Only the developer does this, in a terminal, from `backend/`:

```bash
python -m app.tools.approve check scan_timeline     # show everything, change nothing
python -m app.tools.approve approve scan_timeline
```

1. Run the contract tests: `pytest tests/contract`. They pick up a new folder by themselves.
2. Read the code, the manifest and the report in `docs/tool_reports/`. Look for instructions hidden in the texts.
3. Run `approve`. It shows the manifest, all files that will be locked and the fingerprint. Type the tool's name and version to confirm.
4. Review the change in `tools.lock`, commit it, and restart the app.

| Command | Effect |
|---|---|
| `check` | Shows the tool. Changes nothing |
| `approve` | Approves this version. An older one is retired. Also brings back a retired version, if its code is the same |
| `disable` / `enable` | Switches an approved version off and on. `enable` asks for confirmation, and the code must be unchanged |
| `retire` | Ends the approval. The entry stays, because old traces name it |

Changed code needs a new version number. A version that was approved once can never stand for other code.

The command asks for a terminal, but it cannot prove that a person is typing. The review of `tools.lock` in Git is what counts.

## The fingerprint

It covers the manifest, every `.py` file in the tool's folder, all project modules they import, the modules those import, and `contract.py`. So a change in `app/media/validation.py` also stops every tool that uses it, until you approve a new version. Line endings do not matter.

The files are checked three times:

| When | What happens |
|---|---|
| App start | The registry reads manifest and files. It never imports tool code into the backend |
| Before each run | The gate reads `tools.lock` and all files again. Disabling a tool works without a restart |
| Inside the tool process | Each project file is read once, compared with its approved hash, and exactly those bytes run |

The third check covers a change between the gate's decision and the run. It also ignores `.pyc` files: Python would accept a cached one that holds other code than the source beside it. A module that is not in the fingerprint cannot be imported.

## The gate

`execute_requested(case, registry)` is the only way to a tool. The gate checks the name, approval, code, permissions, limits, media type and arguments. A refusal is written into the trace and the case goes on.

| Code | Meaning |
|---|---|
| `unknown_tool` | No such tool |
| `not_approved`, `disabled`, `retired` | No valid approval |
| `changed`, `missing` | The files are not the approved ones, or were updated since the app started |
| `lock_unreadable` | `tools.lock` is damaged. Then no tool runs |
| `unhealthy` | The tool failed its health check and is off until the next start |
| `not_permitted` | The tool asks for more than any tool may have |
| `wrong_media_type`, `invalid_arguments` | The request does not fit the tool |

Intake's file check does not pass the gate. It is fixed code that nobody can choose, and it runs before a case exists.

## What this does not do

- **It detects changes. It does not stop an attacker who can edit your files.** Whoever can change both the code and `tools.lock`, or the backend itself, can get past it.
- **Installed packages are not fingerprinted.** `uv.lock` pins their versions.
- **An approved tool is trusted.** The runner contains mistakes, but it is a development-level safeguard and not a hardened sandbox. See [TOOL_RUNNER.md](TOOL_RUNNER.md).
- **Approval says nothing about accuracy.** All evidence counts as `weak`, also from a tested tool.

## Later steps

- **A6:** limits on calls and time per case, and switching off tools that keep failing.
- **Stage B:** how the model is shown the tools.
