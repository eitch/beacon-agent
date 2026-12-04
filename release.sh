#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

die() {
    printf 'ERROR: %s\n' "$*" >&2
    exit 1
}

stage="preflight"
on_error() {
    status=$?
    trap - ERR
    printf 'ERROR: Release stopped during %s (exit %s).\n' "$stage" "$status" >&2
    case "$stage" in
        metadata|build)
            printf 'The release metadata may be modified locally; inspect setup.py, beacon_agent/__init__.py, CHANGELOG, and dist/.\n' >&2
            ;;
        commit|tag)
            printf 'Inspect the local release commit and tag before retrying.\n' >&2
            ;;
        push)
            printf 'The release commit and signed tag may exist locally; inspect the remote before retrying.\n' >&2
            ;;
        github)
            printf 'The branch and tag were pushed. Create or inspect the GitHub release for this tag before retrying.\n' >&2
            ;;
    esac
    exit "$status"
}
trap on_error ERR

usage() {
    printf 'Usage: %s <version>\n' "${0##*/}" >&2
    printf 'Example: %s 0.2.7\n' "${0##*/}" >&2
}

if (( $# != 1 )); then
    usage
    exit 2
fi

version="$1"
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || die "Version must use numeric major.minor.patch format."

for command in git gh python3 date; do
    command -v "$command" >/dev/null 2>&1 || die "Required command not found: $command"
done
[[ -x "$SCRIPT_DIR/build-all.sh" ]] || die "build-all.sh is missing or not executable."

git rev-parse --show-toplevel >/dev/null 2>&1 || die "Run this script from a Git working tree."
[[ -z "$(git status --porcelain --untracked-files=all)" ]] || die "The Git worktree must be clean before release."
shallow_repository="$(git rev-parse --is-shallow-repository)" || die "Could not determine whether the Git repository is shallow."
[[ "$shallow_repository" == false ]] || die "Cannot generate release notes from a shallow Git repository. Fetch complete history and tags before releasing."
branch="$(git symbolic-ref --quiet --short HEAD)" || die "A named branch must be checked out; detached HEAD is not supported."
upstream="$(git rev-parse --abbrev-ref --symbolic-full-name '@{upstream}')" || die "The current branch must have an upstream on origin."
[[ "$upstream" == "origin/$branch" ]] || die "The current branch must track its same-named branch on origin (found: $upstream)."
git remote get-url origin >/dev/null 2>&1 || die "The repository must have an origin remote."

git_name="$(git config --get user.name)" || die "Configure git user.name before releasing."
git_email="$(git config --get user.email)" || die "Configure git user.email before releasing."
[[ -n "$git_name" && "$git_name" != *$'\n'* && "$git_name" != *$'\r'* ]] || die "Git user.name must be a non-empty single line."
[[ "$git_email" =~ ^[^[:space:]\<\>]+@[^[:space:]\<\>]+$ ]] || die "Configure a valid single-line git user.email before releasing."

gh auth status >/dev/null || die "Authenticate the GitHub CLI with gh auth login before releasing."

tag="v$version"
[[ -z "$(git tag --list "$tag")" ]] || die "Local tag $tag already exists."
remote_tag="$(git ls-remote --tags origin "refs/tags/$tag" "refs/tags/$tag^{}")"
[[ -z "$remote_tag" ]] || die "Remote tag $tag already exists on origin."

if ! python3 - "$version" <<'PY'
import re
import sys

requested = sys.argv[1]
with open("setup.py", encoding="utf-8") as source:
    setup = source.read()
with open("beacon_agent/__init__.py", encoding="utf-8") as source:
    package = source.read()
with open("CHANGELOG", encoding="utf-8") as source:
    changelog = source.read()

setup_versions = re.findall(r'(?m)^\s*version\s*=\s*["\']([^"\']+)["\']\s*,?\s*$', setup)
package_versions = re.findall(r'(?m)^AGENT_VERSION\s*=\s*["\']([^"\']+)["\']\s*$', package)
changelog_match = re.match(r'^beacon-agent \(([^)]+)\) stable; urgency=low$', changelog, re.M)
if not (len(setup_versions) == len(package_versions) == 1 and changelog_match):
    sys.exit("Expected exactly one release version in setup.py, beacon_agent/__init__.py, and the top of CHANGELOG.")
versions = (setup_versions[0], package_versions[0], changelog_match.group(1))
if len(set(versions)) != 1:
    sys.exit("Release versions in setup.py, beacon_agent/__init__.py, and CHANGELOG must match.")
current = versions[0]
if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", current):
    sys.exit("The current project version is not numeric major.minor.patch format.")
if tuple(map(int, requested.split("."))) <= tuple(map(int, current.split("."))):
    sys.exit("The new version must be greater than the current project version.")
PY
then
    die "Release metadata is inconsistent or the requested version is not newer."
fi

previous_tag="$(git describe --tags --abbrev=0 HEAD 2>/dev/null)" || die "No reachable previous tag found; create or fetch a tag before releasing."
commit_subjects="$(git log --format=%s "$previous_tag..HEAD")" || die "Could not read commits since previous tag $previous_tag."
[[ -n "$commit_subjects" ]] || die "No commits found since previous tag $previous_tag."
mapfile -t entries <<< "$commit_subjects"

if [[ -d dist ]]; then
    shopt -s nullglob dotglob
    existing_dist=(dist/*)
    if (( ${#existing_dist[@]} > 0 )); then
        printf 'WARNING: build-deb.sh deletes and recreates dist/, including existing files.\n' >&2
        if [[ ! -t 0 ]]; then
            die "dist/ is not empty; move or back up its contents, then rerun the release interactively."
        fi
        read -r -p 'Continue and replace the contents of dist/? [y/N] ' confirmation
        [[ "$confirmation" =~ ^[Yy]$ ]] || die "Release cancelled; dist/ was left untouched."
    fi
fi

release_date="$(date -R -u)"

stage="metadata"
python3 - "$version" "$release_date" "$git_name" "$git_email" "${entries[@]}" <<'PY'
import re
import sys

version, release_date, name, email = sys.argv[1:5]
entries = sys.argv[5:]

with open("setup.py", encoding="utf-8") as source:
    setup = source.read()
with open("beacon_agent/__init__.py", encoding="utf-8") as source:
    package = source.read()
with open("CHANGELOG", encoding="utf-8") as source:
    changelog = source.read()

setup = re.sub(
    r'(?m)^(\s*version\s*=\s*["\'])[^"\']+(["\']\s*,?\s*)$',
    lambda match: match.group(1) + version + match.group(2),
    setup,
    count=1,
)
package = re.sub(
    r'(?m)^(AGENT_VERSION\s*=\s*["\'])[^"\']+(["\']\s*)$',
    lambda match: match.group(1) + version + match.group(2),
    package,
    count=1,
)
lines = [f"beacon-agent ({version}) stable; urgency=low", ""]
lines.extend(f"  * {entry}" for entry in entries)
lines.extend(["", f" -- {name} <{email}>  {release_date}"])
with open("setup.py", "w", encoding="utf-8") as destination:
    destination.write(setup)
with open("beacon_agent/__init__.py", "w", encoding="utf-8") as destination:
    destination.write(package)
with open("CHANGELOG", "w", encoding="utf-8") as destination:
    destination.write("\n".join(lines) + "\n\n" + changelog)
PY

stage="build"
printf 'Building release %s; build-deb.sh will replace dist/.\n' "$version"
./build-all.sh
deb_asset="dist/beacon-agent-$version.deb"
tar_asset="dist/beacon-agent-$version.tar.gz"
[[ -f "$deb_asset" ]] || die "Expected Debian package was not produced: $deb_asset"
[[ -f "$tar_asset" ]] || die "Expected distribution tarball was not produced: $tar_asset"

stage="commit"
git add -- setup.py beacon_agent/__init__.py CHANGELOG
git commit -m "Release $version"

stage="tag"
git tag --sign -a "$tag" -m "Release $tag"

stage="push"
git push --follow-tags

stage="github"
notes=""
for entry in "${entries[@]}"; do
    notes+="- $entry"$'\n'
done
gh release create "$tag" "$deb_asset" "$tar_asset" \
    --verify-tag \
    --title "Release $tag" \
    --notes "$notes"

trap - ERR
printf 'Successfully published GitHub release %s.\n' "$tag"
