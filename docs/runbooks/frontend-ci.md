# Frontend CI monitoring

Every push to `feat/frontend` runs the full `ci` workflow. Its final
`frontend-monitor` job waits for the frontend, API, secret scan, deployment harness,
supply-chain and automation tests. A failure, cancellation, skipped job or missing
result blocks promotion and appears in the job summary. The security checks remain
required.

The secret-scanning job has repository contents and pull request **read** permissions
so Gitleaks can enumerate PR commits. It receives no write permission. Push scans
do not exercise that API call, so both push and PR runs must be checked before
delivery.

When all jobs pass, the monitor checks that the tested commit is still the branch
head. It preserves `develop` if present, or creates it from the current `main` if
absent. It then opens one PR from `feat/frontend` into `develop`, or links the
existing open PR. It does not merge the PR or reset either branch.

The monitor uses a pinned `actions/github-script` action with only repository
contents and pull request write permissions. It does not check out or execute
application code in the privileged job. Pull request events never run promotion.
Behavior and failure cases are tested by `.github/tests/ci-monitor.test.cjs`.

The repository must allow GitHub Actions to create pull requests under
**Settings > Actions > General > Workflow permissions**. If that permission is
disabled, the monitor fails visibly; an administrator can enable it and rerun the
failed job. No personal access token is stored in this workflow.

The repository's artifact storage is currently full. Gitleaks continues scanning
and reporting in its job summary, and the SBOM is generated and summarized on the
runner. Artifact uploads are disabled using the actions' documented settings.
Existing artifacts are preserved. Restore storage capacity before reenabling
report uploads if downloadable CI reports are needed.

To inspect and repair a failed run:

```sh
gh run list --repo Benson-Kim/rada-tracker --branch feat/frontend --workflow ci.yml
gh run view RUN_ID --repo Benson-Kim/rada-tracker --log-failed
# Reproduce the failing command locally, fix the cause, validate, commit and push.
git push origin feat/frontend
gh run watch RUN_ID --repo Benson-Kim/rada-tracker --exit-status
```

The GitHub job provides persistent monitoring and PR creation. Code repairs require
an active developer or agent session; this workflow does not have an unattended AI
service configured to change application code. During an active Codex session,
failed logs are reviewed and verified repairs are pushed to this branch. Repository
settings and cloud network access must allow the session to read the GitHub API at
`api.github.com` for that work.
