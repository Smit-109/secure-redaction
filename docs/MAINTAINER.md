# Maintaining Secure Redaction

Use the repository root for the commands below. The shell examples target Linux and Bash with Python 3.11, Git and an authenticated GitHub CLI. Keep tokens, originals and real customer files private.

## 1. Review incoming work

The repository currently has a solo maintainer. Check **Settings → Branches** and collaborator access before adding anyone. The general approval count is zero across main. All four checks are required, including for administrators. CODEOWNERS requests review. The owner personally reviews and merges outside contributions. Reassess the rules before granting write access.

1. Open **Pull requests → Files changed**. Inspect the full diff, including workflow, dependency, permission and build changes. Check every commit for DCO sign-off.
2. If a fork is waiting for workflow approval, review the proposed code first. Use **Approve and run** only for a trusted CI run. This authorizes execution, separate from approving the contribution.
3. For outside PRs, use **Review changes → Request changes** for defects or missing sign-off. After fixes, check the latest revision and all four jobs. Use **Approve → Submit review** when satisfied.
4. Merge only after review. Preserve sign-offs. Verify **Actions → CI** on the resulting main commit. Site changes deploy through **Project website**. Merging alone never publishes release packages.
5. For your own changes, open a PR and inspect the diff and green checks before merging. GitHub does not offer self-approval.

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
