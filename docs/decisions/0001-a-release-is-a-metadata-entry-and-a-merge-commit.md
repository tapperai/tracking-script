# 0001 A release is a metadata entry and a merge commit

Status: ACTIVE
Date: 2026-12-01 (recorded today; the rule is older and lives in `CLAUDE.md` "Release")

## Context
The GTM Community Template Gallery serves the `template.tpl` of the commit named by the FIRST `sha` in `metadata.yaml` on `main`, not HEAD.
This repo is public, so a sha that does not exist, or one lost to a squash, breaks the listing. GTM never auto-updates an imported
template: each container accepts the update in a workspace and publishes.

## Decision
A merge that changes `template.tpl` reaches no customer until its sha is the first `metadata.yaml` entry. Merges are MERGE commits
(`gh pr merge <n> --merge`; squash and rebase are off) so the named sha survives. CI checks that the Gallery-served sha carries the
current template.

## Why
The entry is what the Gallery reads, so it is the one thing that must be true. Squash or rebase merges rewrite the sha the entry names;
that alternative is off.
