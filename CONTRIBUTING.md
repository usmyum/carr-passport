# Contributing

How code gets from your machine into `main`. The short version: **nothing is
pushed to `main` directly — every change is a branch, a pull request, a green
CI run, and a squash merge.**

## The rules on `main`

`main` is protected on GitHub. These apply to everyone, admins included:

| Rule | Why |
|---|---|
| Changes only through a pull request | Every change is reviewable and has a record of why it was made |
| CI must pass: `lint` and `test` | `main` always installs, lints and passes the full test suite |
| Branch must be up to date with `main` before merging | The tests that passed are the tests of what actually lands |
| Conversations must be resolved | Review comments aren't silently dropped |
| Linear history (squash merge only) | One commit per PR on `main`, easy to read and to revert |
| No force pushes, no deletion | History on `main` is never rewritten |

Required approvals are **0** while there's a single developer (GitHub doesn't
let you approve your own PR). Raise it to 1 when a second person joins:
*Settings → Branches → main → Require approvals*.

## Workflow

### 1. Start from an up-to-date `main`

```bash
git switch main
git pull
git switch -c feature/short-description
```

### 2. Name the branch by type

| Prefix | For |
|---|---|
| `feature/` | New behaviour (`feature/garage-organisations`) |
| `fix/` | Bug fixes (`fix/odometer-rollback`) |
| `chore/` | Tooling, dependencies, refactors with no behaviour change |
| `docs/` | Documentation only |

Keep a branch to **one** concern. Two unrelated changes are two PRs.

### 3. Commit

- Subject line in the imperative, ≤ 72 chars: `Add currency to service records`,
  not `added currency` or `WIP`.
- A body when the *why* isn't obvious from the diff.
- Small, coherent commits are nice, but they're squashed on merge — the PR
  title and description become the commit on `main`, so make those good.

### 4. Before pushing

```bash
docker compose exec api ruff check .
docker compose exec api lint-imports
docker compose exec api python -m pytest -q
```

If the change touches models, generate and review a migration (see
[Getting started](README.md#getting-started)) and check it downgrades too:

```bash
docker compose exec api alembic upgrade head
docker compose exec api alembic downgrade -1
docker compose exec api alembic upgrade head
```

### 5. Open a pull request

```bash
git push -u origin feature/short-description
gh pr create --fill        # or open it on GitHub
```

Fill in the PR template: what changed, why, how it was tested, and anything
reviewers must know (breaking API changes, migrations, new env vars).

### 6. Merge

Once CI is green and comments are resolved, **Squash and merge**. The branch
is deleted automatically. Then locally:

```bash
git switch main
git pull
git branch -d feature/short-description
```

### If `main` moved while your PR was open

GitHub will ask for the branch to be updated. Either click *Update branch*, or:

```bash
git switch feature/short-description
git fetch origin
git rebase origin/main
git push --force-with-lease     # your own branch only — never main
```

## Code conventions

Architecture, naming and testing rules live in [CLAUDE.md](CLAUDE.md) — the
same rules apply to humans and AI agents. The ones reviewers check most:

- `router.py` → `service.py` → `repository.py`; never skip a layer.
- New code goes in the right product area, and areas only import downward —
  `lint-imports` fails the PR otherwise (see CLAUDE.md → Product areas).
- Every new module has at least a happy-path test under `tests/<area>/<domain>/`.
- Every schema change has an Alembic migration; never edit the DB by hand.
- New ORM classes are re-exported from `app/db/models.py`.
- Secrets live in `.env` (git-ignored). New settings go in `.env.example`
  with a safe placeholder.
