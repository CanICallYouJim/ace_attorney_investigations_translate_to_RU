# Code Signing Policy

Free code signing is intended to be provided by [SignPath.io](https://signpath.io/), certificate by [SignPath Foundation](https://signpath.org/).

## Scope

- Only `AAI2-RU.exe`, the Windows GUI installer for the open-source MIT-licensed Russian localization patcher in this repository, is signed.
- No copyrighted game binaries or proprietary third-party assets are included in this repository or in `AAI2-RU.exe`. The patcher modifies the player's own legitimately installed copy of *Ace Attorney Investigations Collection* locally on their machine.

## Build Provenance

- All signed release binaries are built exclusively on GitHub-hosted `windows-latest` runners via the public workflow [`.github/workflows/release-exe.yml`](.github/workflows/release-exe.yml) from the `main` branch.
- Source code and release metadata in `main` are publicly auditable.

## Roles

- **Committers & Reviewers**: Repository maintainers (`CanICallYouJim`).
- **Approvers**: Repository owner (`CanICallYouJim`) approves signing requests in SignPath.

## Privacy

- `AAI2-RU.exe` runs locally on the user's PC, collects no telemetry, and sends no personal data. The only optional network request is checking GitHub Releases for newer installer versions.

## Incident Response

- If the repository, maintainer account, CI pipeline, or any signed artifact is suspected of compromise, signing will be halted immediately, affected releases will be withdrawn, and SignPath Foundation will be notified to revoke the certificate if necessary.
