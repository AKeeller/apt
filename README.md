# AKeeller APT repository

This project will publish Debian packages at `https://apt.amoruso.dev`, starting
with [smarthealth](https://github.com/AKeeller/smarthealth). The archive is
still in development. Until it goes live, use the
[smarthealth releases](https://github.com/AKeeller/smarthealth/releases).

## Download packages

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

## How publishing will work

The build will use `reprepro` to generate the
`stable` suite with one component, `main`. Only the configured version of
each package will be published. Earlier releases will remain on GitHub.

- `build/` holds temporary downloads and the repository database.
- `public/` holds the signed archive and website for GitHub Pages.

Both directories are generated locally or in CI and excluded from Git.

## Archive keys

The [public keyring](keys/akeeller-archive-keyring.gpg) contains two keys.

| Purpose | Fingerprint |
| --- | --- |
| Primary key that certifies the signing subkey | `E35E 4991 B796 87BC E285 9569 1C25 8C2E 5762 7E82` |
| Signing subkey for APT release metadata | `4A79 80B4 20DE B742 F264 46F1 688E 0CDF 309D 89A7` |

Keep private keys and revocation certificates outside the checkout.
Only the signing subkey will be used for automated signing.

## License

The [MIT License](LICENSE) covers the repository infrastructure.
Distributed packages retain their own licenses.
