# Maintaining the AKeeller APT repository

This repository publishes prebuilt Debian packages from public GitHub releases.
The files in [packages/](packages/) determine what users can install from
`stable/main`. Each build replaces the archive with the selected versions.

Install Git and Make, start Docker and run commands from the repository root.
The builder supplies the Debian tools. You can prepare a change and run the
contributor checks without the archive signing key or a GitHub token.

[Add a package](#add-a-package) · [Update a package](#update-a-package) ·
[Remove a package](#remove-a-package) · [Test a change](#test-a-change) ·
[Publish](#review-and-publish)

## Add a package

### Check the upstream release

Confirm the upstream project, review the release and check that its license
permits redistribution. The examples below use a fictional package called
`mytool`. Substitute the actual GitHub repository, package and version.

| Item | Required format | Example |
| --- | --- | --- |
| Release | Public, published, stable tag `vX.Y.Z` | `v1.2.3` |
| Asset | `<package>_<version>_<architecture>.deb` | `mytool_1.2.3_arm64.deb` |
| Debian control fields | `Package`, `Version` and `Architecture` match the filename | `mytool`, `1.2.3`, `arm64` |
| Architectures | At least one from [config/distributions](config/distributions) | `amd64`, `arm64`, `armhf`, `i386` |

The current tooling skips `all` and other unlisted architectures. Versions
with Debian revisions, epochs or prerelease suffixes do not match `X.Y.Z`.
The website uses the first line of the Debian description as the summary.

If the release includes `checksums.txt`, provide exactly one SHA-256 entry
per selected package using the bare filename. For example, for a release containing
only Debian packages, run `sha256sum *.deb > checksums.txt` in the upstream
build directory before uploading the assets. Include other formats in the
same command if they share the checksum file.

### Generate the manifest

```sh
make add-package REPO=example/mytool VERSION=1.2.3
```

If the release contains several Debian packages, select one explicitly.
Run the command once per package you intend to distribute.

```sh
make add-package REPO=example/tools PACKAGE=mytool VERSION=1.2.3
```

The command downloads matching binaries, verifies their metadata and available
digests, writes `packages/mytool.json` and prints a diff. It refuses to overwrite
an existing package. Review the new file with `git status --short` and
`cat packages/mytool.json`. A new untracked file is absent from `git diff`.

### Review the four manifest fields

See [smarthealth.json](packages/smarthealth.json) for a working example and
[manifest.jq](scripts/manifest.jq) for the validation rules.

| Field | What to check |
| --- | --- |
| `name` | Debian binary package name, matching the JSON filename without `.json`. |
| `repository` | Upstream GitHub `owner/repository`, which can differ from the package name. |
| `version` | Numeric version without the tag's leading `v`. |
| `architectures` | Each target maps to its own 64-character lowercase SHA-256 digest. |

Compare the hashes with trusted upstream evidence. The tool checks both
GitHub asset digests and `checksums.txt` when present. If neither supplies a
digest, it warns and records the calculated hash. Verify that hash independently
before accepting it. If a previously pinned release changes, investigate the
replacement before changing any digest.

Add the package to the [README installation table](README.md#installation).
The website generates a card for every manifest. To change which package
appears first, put the exact package name on one line in
[config/featured-package](config/featured-package). Otherwise leave it alone.

## Update a package

| Goal | Action |
| --- | --- |
| Check versions locally without changing anything | Run `make check-updates`. |
| Propose all eligible updates now | Run [Check for APT package updates](https://github.com/AKeeller/apt/actions/workflows/check-updates.yml) on `main` with **reconsider** blank. |
| Retry one rejected version | Set **reconsider** to an exact `package@version`, for example `mytool@1.2.4`. |
| Prepare a change yourself | Follow [Manual updates](#manual-updates). |
| Republish versions already on `main` | Follow [Review and publish](#review-and-publish). |

### Automated updates

The [discovery workflow](.github/workflows/check-updates.yml) is scheduled
daily at 00:00 UTC. For an urgent release, wait for the upstream assets to
finish uploading, then select **Actions → Check for APT package updates →
Run workflow**. Choose `main`, start the run and open its summary.

1. **Discovery** compares each pin with the highest stable numeric
   `vX.Y.Z` release in the upstream repository. Drafts and prereleases are
   ignored. An incomplete release is listed with its missing architectures.
   A lookup or manifest error stops the scan before any proposals are sent.
2. **Verification** runs separately for each eligible package. The
   [verifier](scripts/packages.py) checks the current pin, downloads the
   Debian assets and validates their package name, version and architecture.
   Every asset needs an upstream SHA-256 from GitHub or `checksums.txt`.
   Both must match when present. A failure here blocks that package while
   the others can continue.
3. **Proposal** runs on a separate runner. The [PR writer](scripts/create_pr.py)
   validates the proposed manifest against the discovery result and the
   checkout. It writes only `packages/<name>.json` on
   `automation/update-<name>` and checks GitHub's GPG signature on the
   commit before opening a PR. Look in the package review summary for the
   PR link or the reason a rejected release was skipped.

### Review an automated pull request

- Check the upstream release and comparison links. Confirm the repository,
  version, architecture list and per-file hashes against the manifest diff.
  A matching digest verifies the downloaded bytes. Review the upstream
  changes separately.
- Inspect the latest commit and its **Verified** status. If prompted, select
  **Approve workflows to run** in the PR. This starts the build and disposable
  signing checks for the bot's change. See
  [GitHub's workflow trigger rules](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/trigger-a-workflow).
- After the checks pass, merge the reviewed revision. A newer release can
  refresh the same PR, so check the version again before merging.
- Follow the [publication checklist](#review-and-publish) from step 3.
  The separate `apt-signing` approval on `main` authorizes publication.
  The updater leaves merging and environment approval to maintainers.

### Reject or reconsider a release

Close the bot PR without merging to reject the version at its head.
[PR history](scripts/update_history.py) preserves that decision even if the
branch is deleted. A newer eligible version can still be proposed.

A manual **reconsider** run targets only the specified package and version.
Use the Debian package name and omit the tag's leading `v`. The selection
must match the highest stable version, and all required assets must be
available. A typo or ineligible selection fails the run without proposing
other updates. The writer can reopen the matching closed PR if the verified head is intact,
or create a new PR if the branch was deleted.

### Recover a stalled update

| Symptom | What to check |
| --- | --- |
| No PR after a successful scan | Check the package job summary. An unchanged proposal reuses the open PR. A closed, rejected version stays skipped. |
| Missing asset or digest | Wait for upstream to publish the missing files, then start a fresh check. Investigate conflicting hashes before retrying. |
| `main` advanced or a pin changed | Start a new run on the latest `main` so discovery and verification use the same revision. |
| Interrupted branch, commit or PR update | Run discovery again. The writer can resume from a branch at the expected base, reuse a verified commit or repair an outdated PR report. |
| Branch ownership or signature check failed | Inspect the branch history and diff against `main`. Preserve any human work. Unexpected commits, conflicting pins and histories exceeding 100 branch-only commits require manual review. |
| GitHub refuses a write | Check the repository settings below and any branch rules affecting the automation branch. |

### Workflow permissions

In [Settings → Actions → General](https://github.com/AKeeller/apt/settings/actions),
keep **Read repository contents and packages permissions** as the default.
Enable **Allow GitHub Actions to create and approve pull requests** and save.
GitHub groups those capabilities in [one repository setting](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/enabling-features-for-your-repository/managing-github-actions-settings-for-a-repository).
The updater uses the built-in `GITHUB_TOKEN` and leaves approval to maintainers.

The [per-package workflow](.github/workflows/propose-update.yml) runs on
`ubuntu-slim`. Discovery and verification have read-only access. The caller
allows the reusable workflow to request `contents: write` and
`pull-requests: write` for its review job. No updater job uses the
`apt-signing` environment. GitHub signs the Git commit. The archive signing
subkey signs APT release metadata after approval.

### Manual updates

Run `make check-updates` and review the suggested command. For example,
to upgrade mytool to 1.2.4, run the following.

```sh
make update-package PACKAGE=mytool VERSION=1.2.4
git diff -- packages/mytool.json
```

The local updater uses the existing repository, requires a newer version and
includes newly supported architectures. If an existing architecture is
missing, wait for the missing asset or investigate the upstream support
change. Review any architecture changes in the README too.

If neither upstream digest source is available, the manual command prints
a warning and records the calculated digest. Verify it independently before
committing. Run the [local checks](#test-a-change) and follow the
[publication checklist](#review-and-publish).

Only the pinned version is published. Keep upstream assets available so
a clean runner can rebuild the archive. For a broken release, prefer a
corrected release with a higher version so installed clients can upgrade.

## Remove a package

1. Check other packages for dependencies and tell users when updates will end.
2. If the package is featured, select another existing package first. The
   builder requires at least one manifest and a valid featured package.
3. Remove the manifest and any dedicated test script with `git rm`. Remove
   the README entry and update examples that refer to the retired package.
4. Rebuild and confirm that the website and package indexes exclude it.
   Follow the same review and publication process as for an addition.

Removing a manifest ends distribution after deployment. Existing installations
remain on users' systems. Cached files under `build/downloads/` are ignored.

## Test a change

Run the same checks as the initial [archive workflow](.github/workflows/archive.yml)
job in this order.

```sh
make test-packages
make test-keyring test-keyring-lifecycle
make build
make test-signing
```

- `make test-packages` runs offline tests for package management, discovery,
  verification and simulated GitHub PR operations.
- `make test-keyring` verifies reproducible builds and the public payload.
- `make test-keyring-lifecycle` exercises the generated setup commands on
  Debian 12 and 13 with a small test package. The containers use local
  mirrors and disposable signing keys. Docker may need to pull the images.
  Expect APT to reject the unknown signer and expired key before recovery.
- `make build` downloads or verifies cached assets and replaces the local
  archive in `public/`. **It removes previous local archive signatures.**
- `make test-signing` checks the package cards, links and quick install
  commands, then rebuilds and signs the archive with a disposable key.

For a visual check, run `make serve` with Python 3 installed on the host.
Open [the preview](http://127.0.0.1:8080/) and stop it with Ctrl+C. The
displayed installation commands still point to production.

### Installation tests

Maintainers with the [local signing prerequisites](README.md#sign-and-verify-locally)
can run the full installation suite. Other contributors can rely on the
protected workflow for this stage.

```sh
make sign
make test
```

For a shorter run after signing, use `make test TEST_IMAGES=debian:trixie-slim`.
Each compatible package gets a fresh container per image. The suite checks
the candidate, origin, digest, dependencies, installed version and architecture,
then removes and purges the package. Check the logs for the package and
architecture you changed. A passing run can skip packages that do not match
the container architecture.

For additional checks, create `tests/packages/<name>.sh`. The
[installation driver](tests/install.sh) invokes it with Bash in three separate
processes inside the same container. The arguments are the phase and the
pinned version. Return a nonzero status on failure.

| Phase | Example check |
| --- | --- |
| `before` | A dependency is absent before APT resolves it. |
| `installed` | The executable reports the expected version. |
| `removed` | Installed binaries are gone. Configuration may remain until purge. |

See [the smarthealth test](tests/packages/smarthealth.sh) for an example.

## Review and publish

1. Review the manifest diff, upstream assets, website and test output. Stage
   only intended files, check `git diff --cached` and sign each focused commit
   with `git commit -S`. Keep private keys, revocation certificates, `build/`
   and `public/` out of Git.
2. In a pull request, include the upstream release link, architectures,
   verification steps and any untested targets. Pull requests run the build
   checks with a disposable key.
3. A push to `main` or a manual [archive workflow run](https://github.com/AKeeller/apt/actions/workflows/archive.yml)
   on `main` builds the committed manifests. A manual run republishes those
   pins. To pick up a newer release, update its manifest first.
4. Before approving `apt-signing`, check the exact commit, package origins,
   checksums and all code that runs with signing access. **Approval allows
   automatic publication after the remaining checks pass.** The signing job
   rebuilds, signs and tests the archive. GitHub Pages deploys the tested files.
5. Check the [live catalog](https://apt.amoruso.dev/#packages). On a clean,
   compatible Debian system, follow the [one-time setup](https://apt.amoruso.dev/#setup),
   run `sudo apt update` and inspect `apt-cache policy mytool`. Confirm the
   candidate version and `https://apt.amoruso.dev` origin before installing.
   For a removal, verify that the retired package has no entry from this origin.

## Verify production locally

Use a clean checkout of the active deployment as the reference. From the
checkout containing the monitor, run the following with Git, Python 3,
Bash, curl, jq, GnuPG, gpgv and dpkg installed. The full check also needs
Docker. These commands do not update issues or deploy files.

```bash
python3 -B scripts/pages_revision.py
```

Compare the displayed commit with `git rev-parse HEAD`. If they match, run
`python3 -B scripts/health.py` from the clean checkout. Add `--full` for
the installation matrix. If the deployed revision differs, pass
`--reference /path/to/clean/deployed/checkout` to either command instead.
Wait for a stable deployment if no revision was returned.

Check the first failed stage in the logs. If mirror setup or Docker image
retrieval failed, confirm the distribution service is healthy before
investigating the archive. For a signature or checksum mismatch, preserve
the run and deployment IDs, compare the pinned public key and manifest
hashes, and pause signing approvals until the discrepancy is explained.
Never work around an integrity failure by disabling signature checks.
