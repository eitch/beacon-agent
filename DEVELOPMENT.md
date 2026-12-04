# Development

## New version

Update the version in the following files:
* setup.py
* beacon_agent/__init__.py

For a new changelog date:

    date -R -u

Add a change log entry in `CHANGELOG`

Now build all packages:

    ./build-all.sh

Now tag the version and create a new release on GitHub

    git tag --sign -a vx.x.x -m "Release vx.x.x"
    git push --follow-tags

## Automated release

Use `release.sh` from a clean branch that tracks a same-named branch on the `origin` remote. Supply the new numeric `major.minor.patch` version:

    ./release.sh 0.2.7

The script requires `git`, a signed-tag-capable Git configuration, `gh` authenticated for the repository, and the project's build dependencies. It finds the nearest reachable tag (lightweight or annotated) and uses the commit subjects from that tag through `HEAD`, newest first, for both the Debian `CHANGELOG` entry and GitHub release notes. It requires a complete, non-shallow history, a reachable previous tag, and at least one commit since that tag. It verifies that the version in `setup.py`, `beacon_agent/__init__.py`, and the first `CHANGELOG` entry match before updating them. It then uses a UTC RFC 2822 timestamp for the changelog, runs `./build-all.sh`, commits only those three release metadata files, creates the documented signed annotated `v`-prefixed tag, pushes the branch and tag with `git push --follow-tags`, and publishes the versioned `.deb` and `.tar.gz` files with `gh release create`.

**Warning:** `build-deb.sh`, called by `build-all.sh`, deletes and recreates `dist/`. Back up or move any existing contents before running the release. The script asks for confirmation if `dist/` is non-empty; non-interactive runs stop without building in that case.

`build-deb.sh` validates the generated package with host `lintian` when available. Otherwise, it requires Docker and runs Lintian in a temporary `debian:stable-slim` container, installing Lintian there first. The fallback needs a working Docker daemon and network access to pull the image and install packages; Docker, installation, or Lintian failures stop the build rather than skipping validation. If neither host Lintian nor Docker is available, the build fails.

The release is not transactional across the local build, Git push, and GitHub. On failure, the script stops and reports the stage and recovery hint. Inspect the worktree and `dist/` after a metadata or build failure; inspect the local commit and tag after a commit or signing failure; inspect remote state after a push failure; and check for an existing GitHub release after the branch and tag were pushed. Do not retry blindly, since an earlier stage may already have completed. Ensure your signing key is available before releasing, and use `gh release view vX.Y.Z` to check a published release.
