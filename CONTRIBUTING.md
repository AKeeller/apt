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
The website generates a card for every manifest. To change the quick install
selection, put the exact package name on one line in
[config/featured-package](config/featured-package). Otherwise leave it alone.

## Update a package

```sh
make check-updates
```

The [discovery workflow](.github/workflows/check-updates.yml) performs the
same check daily at 00:00 UTC. To check now, open **Actions → Check for APT
package updates → Run workflow**, select `main` and start the run. Open the
summary and compare the pinned versions with the highest stable numeric
release in each upstream repository.

| Result | Next step |
| --- | --- |
| Current or no newer release | Keep the existing pin. |
| Update available | Review the upstream release and the package PR, or prepare a manual update below. |
| Incomplete release | Check the listed architectures and rerun discovery when the missing files appear. |
| Check failed | Inspect the job log. A lookup or manifest error fails the run even if other packages succeeded. |

Local discovery is read-only. On `main`, the Actions workflow also verifies
eligible releases and proposes one pull request per package. Closing a PR
without merging rejects that version. Leave **reconsider** blank for a normal
run. To retry a rejected release, enter exactly `mytool@1.2.4` (substitute
the package and version). The retry targets only that release and requires
it to remain the latest eligible update.

For a manual update, run the suggested command locally.
For example, to upgrade mytool to 1.2.4, run the following.

```sh
make update-package PACKAGE=mytool VERSION=1.2.4
git diff -- packages/mytool.json
```

The updater uses the existing repository, requires a newer version and
includes newly supported architectures. If an existing architecture is
missing, wait for the missing asset or investigate the upstream support
change. Review any architecture changes in the README too.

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
make build
make test-signing
```

- `make test-packages` exercises the package commands with offline fixtures.
- `make build` downloads or verifies cached assets and replaces the local
  archive in `public/`. **It removes previous local archive signatures.**
- `make test-signing` checks the package cards, links and quick install
  commands, then tests signing on a copy with a disposable key.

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
