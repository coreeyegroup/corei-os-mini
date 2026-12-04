# COREI-OS-MINI — AI Contributor Workflow

This workflow applies to Claude, Codex and other AI contributors. GitHub records the decisions, code changes and verification the next contributor needs to continue.

## 1. Confirm the scope of the request

| User request | Authorized work |
|---|---|
| Explain, assess, audit, compare, review or show me first | Read and report findings or a proposal. Wait for an implementation request before editing the repository. |
| Build, fix or implement | Make the requested changes on an isolated branch, test them and report the result. Follow the user's instructions on publishing. |
| Push, open a PR, merge or deploy | Perform the actions the user explicitly authorizes. Treat each as a separate action. Authorization to push or merge does not grant authorization to deploy to Ubuntu. |

A question, criticism or request for an explanation does not by itself authorize a code change. “Why are the duplicate workflow buttons still there?” calls for an explanation. “Remove the duplicate workflow buttons and open a PR” authorizes the fix and a PR.

## 2. Check for parallel work before editing

1. Fetch the latest `main`, record the starting commit and inspect applicable repository instructions.
2. Review open PRs, recent commits and relevant branches for overlap. Check shared routes, deployment forms, migrations and version manifests even when the feature names differ.
3. Use a dedicated branch or worktree and keep unrelated local edits out of the change.
4. If another contributor is changing the same files or behavior, record the overlap in the PR or commit handoff. Integrate compatible changes and rerun tests. Ask the user to decide if the changes require incompatible product behavior.
5. State the limits of the review. A GitHub check covers visible branches and PRs. Unpublished local work becomes visible when the contributor shares it.

## 3. Preserve existing features and behavior

- Reuse the strategy registry, Studio, research tools, deployment forms and controls where they serve the requested purpose.
- When reorganizing the UI, check both **Scan by instrument** and **Scan by strategy**, saved workspace layouts, direct URLs, bookmarks and role-based access. Verify affected entry points through the normal user workflow.
- Distinguish duplicate navigation from duplicate saved records. Removing a duplicate button provides no authorization to delete saved strategies, evidence or deployments.
- Preserve approval and deployment boundaries. A Paper proposal, an approved proposal and a live deployment are separate actions. Verify that navigation changes respect the existing controls.

## 4. Keep the release version consistent

When a release bump is in scope, follow the repository's release convention and keep these values aligned.

| File | What to check |
|---|---|
| `VERSION` | Repository release version |
| `backend/pyproject.toml` | Backend package version |
| `ui/package.json` | UI package version |
| `ui/package-lock.json` | Top-level and root package versions |

Check `main` and open release PRs before assigning a version and again before merging. If another branch takes the proposed version, integrate the latest `main`, select the appropriate available version, update the manifests together and rerun affected checks. After an authorized merge, verify the version and commit on `main`.

## 5. Leave a handoff in GitHub

Use the [repository PR template](../.github/pull_request_template.md) when a PR is in scope. For a push without a PR, record the handoff in the commit message. Give the next contributor enough information to continue without the original chat:

- The user-authorized outcome, starting commit and related PRs.
- The behavior before and after, including compatibility for existing records, workflows and links.
- Overlapping work, how it was integrated, and any open decision.
- Checks actually run, their results, and what remains unverified.
- The version if it changed, commit or PR, deployment status, and Ubuntu update and verification steps when requested.

Update repository documentation when changing a durable convention, workflow or operator procedure. Keep proposed follow-up work distinguishable from the changes delivered.

## 6. Verify the exact revision being handed off

Before an authorized merge, check the latest `main`, review the final diff and verify the affected behavior on the revision being merged. Report **implemented**, **pushed**, **merged** and **deployed** as separate outcomes. A green GitHub run verifies the tested revision. Deployment to the Ubuntu VPS requires its own verification.

## Historical examples

- **1.4.1** integrated the strategy workflow with the broker and risk changes from a concurrent release. The strategy work moved to 1.4.1 after the other release used 1.4.0. [PR #71](https://github.com/coreeyegroup/corei-os-mini/pull/71) · [PR #72](https://github.com/coreeyegroup/corei-os-mini/pull/72)
- **1.4.2** consolidated strategy navigation and verified that an old Setup bookmark still opens the exact strategy version and evidence. The implementation and merge were outside the scope of the explanation-only request. Use this case to apply the authorization rules in section 1. [PR #74](https://github.com/coreeyegroup/corei-os-mini/pull/74)
