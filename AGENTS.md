# Repository Guidelines

## Project Structure

- `validator/` contains the baseline, runner, prediction schema, and student implementation in `solution.py`. `workflow/` provides the CLI for authoring tasks, generating runs, scoring predictions, and checking submissions.
- `artifacts/`, `inputs/`, and `seed_labels.json` supply the released runs, input data, and labels. Keep authored tasks in `tasks/<task_id>/`, generated runs in `runs/`, and predictions in `output/`.
- `harbor/template/` scaffolds packages under `harbor/tasks/`. `harbor/example/` shows a complete task and verifier. `infrastructure/` and `scripts/` support Modal deployments.

## Setup and Development Commands

Run these commands from the repository root.

- `uv sync` installs dependencies using the repository’s Python 3.12 pin.
- `uv run python -m validator.runner --artifacts artifacts --out output/predictions.json` evaluates seed runs with your validator. Configure the Modal endpoint in `.env` using `.env.example` and the setup instructions in `ASSIGNMENT.md`. Keep credentials out of Git.
- `uv run python -m workflow validate-tasks` checks task descriptors and input paths. The `generate`, `score`, and `package` subcommands generate agent runs, score predictions against labels, and scaffold Harbor tasks, respectively.

## Coding Style and Naming

Use four-space indentation, `snake_case` for functions and variables, and type annotations for new Python interfaces. Follow nearby formatting. Preserve the `validate(run)` signature and the prediction schema. Match each `task_id` to its directory name, such as `sales-by-region`, and use `run_id` to identify individual runs.

## Testing Guidelines

Write Harbor verifier checks as pytest `test_*` functions in `tests/test_state.py`. Assert task-specific expected values alongside output format checks. Run `uv run harbor run -p harbor/tasks/<task_id> -a oracle` with Docker and confirm a reward of `1.0`. Run `uv run python -m workflow check-submission` before submission to verify structure, oracle rewards, and the required mutant rewards of `0` and `1.0`. Add `--skip-harbor-runs` for structure-only checks.

## Commits and Pull Requests

Git history uses brief, descriptive subjects without a formal prefix. If opening a pull request, summarize the change, include relevant verification results, and link any related issue. Follow the deliverables checklist in `ASSIGNMENT.md` for coursework submissions.
