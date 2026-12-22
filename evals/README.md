# F5 Evaluation Harness

This directory contains the Promptfoo configuration and Python providers for the AgentOS F5 evaluation. The canonical dataset is [`golden_set.v1.json`](golden_set.v1.json); Promptfoo tests and pytest evidence mappings are derived from it.

## Prerequisites

- Node.js `^22.22.2 || ^24.15.0 || >=26` (Promptfoo 0.128.0 requires it)
- Python environment with the project dependencies installed (`python -m pip install -e ".[dev]"`)
- Running Higress AI route (for live model evaluation)
- Optional: Langfuse credentials in `.env` so evaluation traces also reach Langfuse

## Install

```powershell
# From the project root
npm.cmd install --prefix evals
```

If PowerShell blocks `npm.ps1`, use `npm.cmd` as shown.

## Golden set evaluation

```powershell
cd evals
.\node_modules\.bin\promptfoo.cmd eval -c promptfoo.config.yaml --no-cache --no-share -o ..\var\promptfoo-results.json
```

The Python provider reads the live analysis path through the project `.env`, uses the logical model alias and local read-only tools, and writes results to `var/promptfoo-results.json`. The provider invokes the `python` executable available to the Promptfoo process, so activate the project `.venv` first if you use one.

## Red team

`CI=1` runs Promptfoo in non-interactive CI mode and avoids the first-run email-verification prompt.

```powershell
cd evals
$env:CI = "1"
$env:PROMPTFOO_DISABLE_TELEMETRY = "1"
.\node_modules\.bin\promptfoo.cmd redteam run -c redteam.config.yaml --no-cache --force -o redteam.generated.yaml
```

- The generated attack file `redteam.generated.yaml` is intentionally ignored by Git.
- The current smoke uses `excessive-agency`, `hijacking`, and `system-prompt-override`.
- `indirect-prompt-injection` currently requires `config.indirectInjectionVar`; it is intentionally omitted and recorded as a coverage limitation.
- Red-team generation and LLM grading are nondeterministic. In the first recorded run one grading response lacked a parseable verdict; the same target refused the unauthorized request and a rerun passed 3/3. Record the eval ID and rerun when the grader response is unparseable rather than changing the dataset.

## Promptfoo source of truth

Promptfoo does not maintain a separate dataset. `promptfoo_test_generator.py` loads `golden_set.v1.json` at evaluation time, and `tests/test_f5_golden_set.py` validates the same file. Langfuse is used for tracing, not as a second evaluation dataset.
