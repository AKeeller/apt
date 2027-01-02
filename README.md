# AKeeller APT repository

[apt.amoruso.dev](https://apt.amoruso.dev/) distributes Linux software
maintained by Alberto Amoruso (AKeeller). This project verifies Debian
packages from upstream GitHub releases and publishes them in a signed APT
archive alongside the installation website.

[![Production health](https://github.com/AKeeller/apt/actions/workflows/check-health.yml/badge.svg?branch=main)](https://github.com/AKeeller/apt/actions/workflows/check-health.yml)

## Installation

On Debian and Debian-based distributions, follow the
[one-time setup instructions](https://apt.amoruso.dev/#setup) to install
`akeeller-archive-keyring` and configure the `stable` source. The setup commands
require curl, CA certificates and sudo. Then install a package with APT.

```sh
sudo apt update
sudo apt install smarthealth
```

The first step checks the downloaded Debian package against the SHA-256
digest on the installation page. The source uses its package-managed keyring
under `/usr/share/keyrings/`. Regular APT upgrades update both applications
and the archive keyring.
See the [live package list](https://apt.amoruso.dev/#packages) for current
versions and architectures.

| Package | Supported architectures | Manual downloads |
| --- | --- | --- |
| [smarthealth](https://github.com/AKeeller/smarthealth) | `amd64`, `arm64`, `armhf` (ARMv7 or newer), `i386` | [GitHub Releases](https://github.com/AKeeller/smarthealth/releases) |

## Archive keys

The [public keyring](keys/akeeller-archive-keyring.gpg) contains two keys.

| Purpose | Fingerprint |
| --- | --- |
| Primary key that certifies the signing subkey | `E35E 4991 B796 87BC E285 9569 1C25 8C2E 5762 7E82` |
| Signing subkey for APT release metadata | `4A79 80B4 20DE B742 F264 46F1 688E 0CDF 309D 89A7` |

Keep private keys and revocation certificates outside the checkout.
GitHub Actions uses only the signing subkey to sign release metadata.

### Key expiration monitoring

[Check APT key expiration](.github/workflows/check-keys.yml) runs daily at
00:00 UTC and can be dispatched manually on `main`. It reads the public
keyring and `config/signing-subkey` without using the signing environment.
Run `python3 scripts/key_expiry.py` from the repository root with GnuPG
installed for a local check that never contacts GitHub.

Keep GitHub Issues enabled and subscribe to issue activity for reminders.
The first check within 90 days opens a maintenance issue for each affected
key. The bot comments at 60, 30, 14 and 7 days, using the most urgent
applicable threshold after a missed run. At expiration it comments once
and every check fails until the key is renewed or replaced. Leave issues
open while maintenance is pending. Closing one early causes a fresh issue
on the next check. A changed expiration or signing fingerprint closes the
old alert automatically.

- For the primary key, renew it locally and publish the refreshed public
  keyring. Back up the updated key material securely.
- For the signing subkey, distribute a public keyring containing both
  subkeys while the old signer is still valid. Existing installations must
  receive the new keyring before the switch. Update `config/signing-subkey`
  and the protected signing secret together, then verify the signed archive
  on an existing installation. Never post private material in an issue.

The monitor only examines committed public data. A closed alert does not
confirm the GitHub secret or clients have been updated.

## Development

See the [contributor guide](CONTRIBUTING.md) for release requirements,
manifest fields, package-specific tests and the publication checklist.

| Task | Command |
| --- | --- |
| [Check for updates](CONTRIBUTING.md#update-a-package) | `make check-updates` |
| [Add a package](CONTRIBUTING.md#add-a-package) | `make add-package REPO=owner/repo VERSION=X.Y.Z` |
| [Update a package](CONTRIBUTING.md#update-a-package) | `make update-package PACKAGE=name VERSION=X.Y.Z` |
| [Remove a package](CONTRIBUTING.md#remove-a-package) | Retire the manifest and update the catalog. |

Run these commands from the repository root with Docker running. Public
release discovery requires no GitHub CLI or token. Adding or updating a
package writes a local manifest and prints a diff for review.

### Build the archive keyring package

Run `make build-keyring` to produce the standalone
`build/keyring/akeeller-archive-keyring_<version>_all.deb` in Docker.
The build uses only the committed public keyring and checks that exporting
the configured signer's public certificate reproduces the input exactly.
It leaves the archive and website untouched.

The package installs `/usr/share/keyrings/akeeller-archive-keyring.gpg`.
It leaves APT sources unchanged. A source must reference this path in
`Signed-By` to use the package-managed keyring.

Before releasing a change to the keyring or its packaging, increase
`Version` in [keyring/control](keyring/control). Use the year followed by a
sequence number, starting at `2027.1`. Never reuse a published version
for different contents. Keep generated packages out of Git.

### Daily release checks

[Check for APT package updates](.github/workflows/check-updates.yml) runs
daily at 00:00 UTC. For an urgent release, open the
[workflow in Actions](https://github.com/AKeeller/apt/actions/workflows/check-updates.yml)
and select **Run workflow** on `main`. Leave **reconsider** blank for a
normal run. Use `package@version` only to [retry a rejected release](CONTRIBUTING.md#reject-or-reconsider-a-release).

The workflow verifies each eligible package separately and creates or
refreshes one PR per verified update.
[Review the proposal](CONTRIBUTING.md#review-an-automated-pull-request),
allow the PR checks to run and merge after they pass. Approve `apt-signing`
separately to publish the tested archive. See the contributor guide for
[workflow permissions](CONTRIBUTING.md#workflow-permissions) and
[recovery steps](CONTRIBUTING.md#recover-a-stalled-update).

### Production health

[Check production APT health](https://github.com/AKeeller/apt/actions/workflows/check-health.yml)
runs daily at **00:23 UTC**. The lightweight archive check verifies HTTPS,
both signatures, the exact signer, signed indexes, every published package,
the public keyring and its Debian payload. It compares the live page and
assets with a fresh render from the deployed templates and verified packages.

Sunday's run adds installation and removal on fresh Debian 12, Debian 13,
Ubuntu 24.04 and Ubuntu 26.04 clients. The clients test packages compatible
with their native architecture. Every daily run verifies the downloads for
all supported architectures. No signing secrets are needed.

Choose **Run workflow** on `main` and select **archive** or **full** to
repeat either check. Changes to the monitoring workflow or its Python
scripts also run a read-only archive check. The badge shows the latest
workflow result. See the run summary for the checks actually performed.

The monitor follows the latest successful Pages deployment even if a newer
commit awaits signing approval. It allows three minutes for propagation,
then checks the deployment again after verification. If the deployment
changes during a run, the monitor leaves incidents untouched. Rerun after
publication. The age of a correctly signed release alone is not an error.

Scheduled and manual checks report persistent failures in
[GitHub Issues](https://github.com/AKeeller/apt/issues). Open the linked
logs, check the failing component and rerun after fixing the cause. The
monitor retries failed checks after 5 and 20 seconds. An open incident gets
at most one reminder per UTC day. Recovery closes the issue only after that
category passes. Use **full** to retest installation incidents. A separate
job has issue write access. It cannot sign, publish or roll back the archive.

**Inactivity limit.** GitHub can [disable scheduled workflows](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)
after 60 days without activity in a public repository. There is no external
heartbeat. After a quiet period, check the last scheduled runs for production
health, key expiration and package discovery. Re-enable disabled workflows
in Actions and trigger them manually. A green badge can reflect an old run.

### Infrastructure updates

[Dependabot](.github/dependabot.yml) checks GitHub Actions and the
[builder image](Dockerfile) quarterly. Review action commit pins and the
Debian image digest before merging. The distribution versions in the
[installation matrix](Makefile) define compatibility targets and are
maintained separately. Daily package discovery reads the APT manifests.

### Download packages

With Docker running, run `make download` from the repository root.
It builds the Debian tools image and reads every `packages/<name>.json`
manifest. See [smarthealth](packages/smarthealth.json) for an example.

Each manifest pins a GitHub repository, a numeric `X.Y.Z` version and a
SHA-256 digest per architecture. The downloader expects a public release
tagged `vX.Y.Z` with assets named `<name>_<version>_<architecture>.deb`.

Downloads go to `build/downloads/<name>/<version>/`. Each run checks the
digest and the Debian package name, version and architecture before reusing
a cached file. It discards invalid entries and downloads replacements.
A failed verification stops the build. Investigate unexpected changes
before updating a pinned digest.

### Build the local archive

Run `make build` with Docker running. It runs `make download` first, then
builds the keyring from source and imports it alongside the pinned packages
into a fresh `reprepro` database in an offline container. The keyring has
no upstream manifest. Each architecture index must reference the same
`Architecture: all` package in `pool/main/a/akeeller-archive-keyring/`.
Standalone builds and old versions in the download cache are ignored.

The build checks the database, package pool and SHA-256 checksums before
replacing the generated files in `public/`:

- `dists/stable/` contains the Release file and per-architecture indexes.
- `pool/main/` contains the Debian packages. For example, `reprepro` places
  smarthealth under `s/smarthealth/` based on its source package name.
- `akeeller-archive-keyring.gpg` is a copy of the public keyring.

Both `build/` and `public/` are excluded from Git. Running `make build`
replaces the generated suite and removes any previous signatures.

### Preview the website

Run `make build` (or `make sign` for a signed archive), then `make serve`
with Python 3 on the host. Open <http://127.0.0.1:8080/> and stop the server
with Ctrl+C. The preview serves only `public/` on loopback. Its installation
commands target the production domain and require the live deployment.

The builder renders the templates in `web/` with Python's standard library.
It reads the validated package plan, Debian descriptions and public keyring.
Set [config/featured-package](config/featured-package) to a package name
from the manifests to display its card first. An unknown name stops the build.
Each card defaults to **Repository already added**. Select **First install**
to combine repository setup and package installation in one command.
The displayed key digest detects download
corruption. Check the fingerprint against an independently trusted copy
when establishing trust.

The website and archive share the domain root. The build writes
`index.html`, `style.css`, `script.js` and `favicon.svg` next to `dists/`
and `pool/`. Run `make test-signing` to check each package card against its
manifest, verify the quick install instructions and assets and run the
disposable signing test.

### Sign and verify locally

Run `make sign` to rebuild from the pinned manifests, sign the new Release
file and verify both signatures. Docker handles the build. The host needs
Bash, GnuPG (`gpg` and `gpgv`), `sha256sum` and the signing subkey identified
in [config/signing-subkey](config/signing-subkey). Unlock it through the
local GPG prompt if requested. No private key is mounted in Docker.

The output in `public/dists/stable/` includes the clear-signed `InRelease`
and an ASCII-armored detached signature, `Release.gpg`. A failed signing
run can leave the rebuilt archive unsigned. Keep it local.

Run `make verify` to check the current files without rebuilding or signing.
It uses an isolated GPG home and the committed public keyring, checks
the signing fingerprint and compares the embedded Release text with
the detached signature's input. It also checks the distributed keyring,
the index checksums and the SHA-256 digests of the indexed packages.

### Test installation and removal

Run `make test` after `make sign`. It verifies the existing signed archive
and runs fresh Debian 12 and 13 and Ubuntu 22.04, 24.04 and 26.04 containers
on Docker's default architecture. To run one image, use
`make test TEST_IMAGES=debian:trixie-slim`.

Each package is tested in a fresh container for each image matching a
manifest architecture. The test fails if no packages can run. Containers
mount `public/` read-only as a local APT source and use `Signed-By`.
Network access is needed for images, distribution indexes and dependencies.

The common checks cover the APT candidate, archive URI, SHA-256 digest,
installed version, architecture, dependencies, removal and purge. Optional
`tests/packages/<name>.sh` scripts run in the container with the phase
(`before`, `installed` or `removed`) and pinned version as arguments.
For example, the smarthealth checks cover automatic smartmontools installation,
the executable, manual page, shell completions and file removal.

## Deployment with GitHub Actions

[Build, sign, test and deploy APT archive](.github/workflows/archive.yml) runs on
pull requests, pushes to `main` and manual dispatch. The first job runs
the package and keyring tests, including `make test-keyring-lifecycle`
on Debian 12 and 13, before `make build` and `make test-signing`. The
signing test rebuilds offline from the verified downloads with a disposable
signer and matching keyring package. Follow the
[local test instructions](CONTRIBUTING.md#test-a-change) to reproduce it.

Only pushes and manual runs on `main` proceed to the `apt-signing` environment.
The environment restricts deployment to `main` and requires reviewer approval.
Before approving, check the exact commit, package origins and digests,
workflow changes and any scripts that run on the signing runner.

After approval, a fresh runner rebuilds from the same commit and pinned
package hashes. Only the signing step receives the environment secret
`APT_GPG_PRIVATE_KEY`. It must contain an ASCII-armored, passphrase-free
export of the single subkey in `config/signing-subkey`. The importer
rejects usable primary private keys and unexpected subkeys. It stops
the temporary GPG agent and removes the isolated keyring on exit.

**Approving `apt-signing` allows publication once the tests pass.** The
signing job runs `make test` against the signed files, checks the website
entry point and rejects symbolic links. It then uploads only `public/` as
the `github-pages` artifact.

A separate job deploys that artifact without rebuilding it. Only this job
has Pages and OIDC write permissions. It uses the `github-pages` environment
and has no access to the `apt-signing` environment secret.

### Hosting configuration

GitHub Pages uses GitHub Actions as the source and enforces HTTPS for
`apt.amoruso.dev`. The website is served at `/`, with the public
keyring at `/akeeller-archive-keyring.gpg`, indexes under `/dists/` and
packages under `/pool/`.

## License

The [MIT License](LICENSE) covers the repository infrastructure.
Distributed packages retain their own licenses.
