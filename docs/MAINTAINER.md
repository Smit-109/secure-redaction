# Maintaining Secure Redaction

Use the repository root for the commands below. The shell examples target Linux and Bash with Python 3.11, Git and an authenticated GitHub CLI. Keep tokens, originals and real customer files private.

## 1. Review the first pull request

1. Open **Pull requests** and select the release preparation PR. Under **Files changed**, review packaging, checks, dependency changes and the demo. The GIF uses synthetic data.
2. Open **Checks**. Require green Python, web, Windows and macOS jobs. For a red job, open the first failing step, reproduce it on a trusted branch, push a fix and wait for the new checks. Windows and macOS currently run unit tests only.
3. Open **Reviewers** and request an eligible code owner. At setup, main required one approval including code-owner review, and the only listed owner was the repository owner. If you authored the PR, you cannot approve it yourself. If GitHub blocks merging, arrange a trusted second maintainer with appropriate access and code ownership on the base branch through repository governance. A change to CODEOWNERS inside the pending PR cannot approve that PR. Keep protections in place. Do not grant access to a stranger to unblock a merge.
   - For a single-owner repository, first identify someone you already trust to maintain this code. Discuss the responsibility privately. Only if you authorize write access, open **Settings → Collaborators → Add people**, verify their account and invite them. Write access is consequential.
   - Once they accept, have **them** author a separate PR against main adding their GitHub handle alongside yours on the wildcard and applicable specific lines in `.github/CODEOWNERS`. Review that small PR yourself as the existing code owner, check CI and merge it. Use the stricter review process for security-critical files.
   - Update the release branch from main, wait for CI again and ask the new eligible owner to review the actual changes. If GitHub still shows a blocked review, inspect the rule before proceeding. Without a trusted reviewer, leave the PR open.
4. After review, use **Squash and merge** if available. Preserve the DCO sign-off in the commit message. Check **Actions → CI** for the resulting main commit. The merge alone creates no tag or release.
5. Check dependency PRs #4, #5 and #6 after merge. If still open, compare the installed versions with their requested versions and close superseded PRs with a link to the merged change. Do not merge obsolete lockfiles.

## 2. Qualify the candidate

Run the following in a clean clone of your reviewed main branch. Use a fresh clone if your usual folder contains work in progress.

```bash
git clone https://github.com/Smit-109/secure-redaction.git secure-redaction-review
cd secure-redaction-review
git log -1 --oneline
make setup
make lint scan test web-test web-build
PATH="$PWD/.venv/bin:$PATH" bash scripts/test_wheel.sh
.venv/bin/python scripts/version.py
```

Expect `v0.1.0-rc.1` for the first candidate. The Python CLI spells it `0.1.0rc1`. Follow the [synthetic walkthrough](../README.md#quickstart) and verify the downloaded receipt using the CLI. The receipt checks artifact integrity. Review every sensitive region separately.

Before public launch, complete the [release checklist](RELEASE_CHECKLIST.md). Ask an independent security reviewer to examine ingestion isolation, output verification, local API access, receipt handling and deployment assumptions. Record scope, commit, findings and retest outcomes privately. Keep team mode experimental. Arrange 8–10 consent-based trials using fictional files. Ask each participant to install, find the missed ID, mask it and verify the output without coaching. Track completion, time, errors and OS. Never collect real documents.

## 3. Create a draft only after owner approval

**A pushed tag is public even when the release is a draft.** Confirm the release decision and main CI first. Run each command separately and stop on errors.

```bash
git switch main
git pull --ff-only origin main
git fetch --tags
git status --short
git rev-parse HEAD
gh run list --workflow ci.yml --branch main --commit "$(git rev-parse HEAD)"
tag=$(python3.11 scripts/version.py)
echo "$tag"
git tag --list "$tag"
```

The working tree and tag list should be empty. Confirm the printed version, commit and successful CI run. For the first RC only, run the following after approval.

```bash
git tag -a v0.1.0-rc.1 -m "Secure Redaction 0.1.0 release candidate 1"
git push origin refs/tags/v0.1.0-rc.1
```

Open **Actions → Release Artifacts**. If it fails, read the first error. Rerun only transient failures. For a code defect, fix it in a new PR and prepare another candidate. Never move a published tag.

Open **Releases → Draft → Edit**. Check the commit, prerelease checkbox, supported platform, limitations, wheel, source archive, offline archive, SBOM and SHA256SUMS. Download all assets into one empty directory. Run `sha256sum -c SHA256SUMS`, then follow [offline installation](OFFLINE_INSTALL.md) on a matching machine. Record any failures and leave the draft unpublished. Checksum verification alone does not authenticate the publisher.

Publish only with explicit owner approval and completed launch gates. Keep the prerelease flag for an RC. Verify the public download in a signed-out browser. If a serious issue appears, pause promotion, warn users, use private reporting for sensitive findings and issue a corrected version. Never overwrite distributed binaries.

## 4. Prepare later releases

After the first tag, start on a clean, up-to-date main branch. Run one command.

```bash
bash scripts/release_pr.sh auto
```

This computes the next RC while a candidate is active. After stable versions it uses conventional commits. A breaking change selects major, a feature selects minor and other changes select patch. Review the proposed changelog, especially any public 1.0 transition. Type `yes` only if you certify the DCO and authorize the branch and PR. Declining retains local edits. Run `python3.11 scripts/version.py --prepare auto` instead for a local diff only.

Use `stable` instead of `auto` only to promote a qualified candidate. Use `minor-rc` to start a new minor candidate from stable. Repeat review and tag steps using the new printed version. The helper never publishes. Schema and policy versions change separately when their contracts change.

## 5. Handle contributions and launch

- Check **Issues** weekly. Ask for the version, OS and smallest synthetic reproduction. Route potential vulnerabilities to [private reporting](https://github.com/Smit-109/secure-redaction/security/advisories/new). Never request real files or session URLs.
- Review untrusted PRs in GitHub. Check DCO, dependency changes, workflow permissions, negative tests and evidence. Follow [CONTRIBUTING.md](../CONTRIBUTING.md) for isolation. Request changes before merging when checks or evidence are missing.
- After approval, share the public release link and demo with one relevant community first. Follow its self-promotion rules. Suggested copy follows.

> I maintain Secure Redaction, an open-source tool for masking PDFs and images locally. Our synthetic demo shows a fictional ID the detector missed and how to cover it manually. I would welcome feedback on installation and review. Please try fictional data only and report your OS and the first step that caused trouble.

- Review **Insights → Traffic** alongside successful installations, verified exports and actionable feedback. Views and clones alone do not establish successful use.
- PyPI, desktop installers and hosted container releases require separate packaging, platform tests, publisher authorization and release decisions. This workflow uploads GitHub draft assets only.
