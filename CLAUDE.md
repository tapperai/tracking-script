# tracking-script

Single-file GTM Community Template (`template.tpl`).
It injects `https://monitor.tapper.ai/bundle.js` and calls `tapper.init(pk)`.
Its `access_globals` permission allows execute only on the exact key `tapper.init`.
No build. `package.json` holds one devDependency, `vitest` (exact pin). Vitest only runs `scripts/test-changed.test.mjs`.
The template and its validation are plain python3 and node.

**PUBLIC repo.** These rules apply to every commit, PR, issue, comment and doc:
- No customer names, counts, rates or domains.
- No internal table or dataset names.
- No quotes from people.
- Technical change only. The why and the evidence go in a private repo.

GitHub keeps every earlier revision of a PR or comment body. So get it right the first time.
Never put an internal hostname, project id or instance name in a file, commit message, PR or issue.
`scripts/leak-guard/` is a byte-identical copy of the design-system canon, minus its rules file.
It runs over the checkout in the required validation job with `--redact`.
The rules are never committed here (the file is in `.gitignore`). CI reads them from the repo secret `LEAK_DENYLIST_ENC`.
To run the guard locally, copy the rules file from design-system into `scripts/leak-guard/`. Never commit it.

## Release
No deploy job. The GTM Gallery serves the `template.tpl` of one commit, not HEAD.
That commit is the one that the FIRST `sha` in `metadata.yaml` on `main` names.
The Gallery picks up a new first entry in typically 2-3 days.
A merge that changes `template.tpl` reaches no customer until that sha is the first entry.
GTM never auto-updates an imported template. Each container accepts the update in a workspace and publishes it.
Merges are MERGE commits (`gh pr merge <n> --merge`; squash and rebase are off), so the named sha survives.
How to see what the Gallery serves now: `docs/tracking-script/ENVIRONMENT_SPINUP.md`.

## Tests
Local command: `node scripts/test-changed.mjs` (`-- --list`, `-- --base <ref>`).
It validates the template and runs its tests. It prints the `Tests: local (...)` trailer.
CI runs the same validation on every ready PR (`Validate template.tpl (pre-deploy gate)`, about 10 s).
The ruleset on `main` is disabled, so never merge on red.
Detail: `docs/tracking-script/ENVIRONMENT_SPINUP.md`.

## Fleet rules (full text: umbrella `CLAUDE.md`)
PRs target `main`. There is no dev branch, and nothing promotes.
Identity, one review per release, approval gate and the config standard come from the umbrella file.
The `Tests:` line is the root index's "Shipping".

## Customer copy
The root index's Product rules apply (copy sells, one sales-wide platform list).
The template's field labels and help text are customer copy.

## Docs
Skill `docs-rule`. Pages (old layout):
- `docs/tracking-script/SPEC.md` (template, permissions, release).
- `docs/ecommerce-events/SPEC.md` (the e-commerce tag).
- `docs/tracking-script/TESTING.md` (validator, `___TESTS___`, manual GTM Preview check).
- `docs/tracking-script/ENVIRONMENT_SPINUP.md` (CI and Gallery mechanics).

New choices go in `docs/decisions/NNNN-title.md`.
`docs/BACKLOG.md` is the living list of asks:
1. Capture a new ask BEFORE you start.
2. When the ask ships, delete the row. The git log is the record.

In `docs/BACKLOG.md`, unverified code goes under `## P0 - needs verification`.

Engineering standard (what is used where, patterns, docs, order of work): loop `docs/engineering-standard/STANDARD.md`.
