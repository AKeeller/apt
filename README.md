# AKeeller APT repository

This project will publish Debian packages at `https://apt.amoruso.dev`, starting
with [smarthealth](https://github.com/AKeeller/smarthealth). The archive is
still in development. Until it goes live, use the
[smarthealth releases](https://github.com/AKeeller/smarthealth/releases).

## How publishing will work

Each package will have a JSON manifest pinning its release version and the
SHA-256 checksum of each architecture's package. Local builds and GitHub
Actions will use the same Debian Docker image and Makefile.

The build will verify the downloads and use `reprepro` to generate the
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
