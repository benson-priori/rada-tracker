#!/usr/bin/env bash
# Fetch the web artefact that CI run <run-id> packed for <sha> onto the droplet, for deploy.sh's RADA_WEB_ARTEFACT.
# The laptop only asks GitHub for the short-lived download URL; the bytes go from GitHub straight to the droplet.
# The droplet keeps the zip only when its SHA-256 equals the digest GitHub recorded for the artefact, the tarball
# inside passes its own .sha256, and its MANIFEST names <sha>. The token comes from GH_TOKEN and never reaches argv
# or the droplet; the URL reaches the droplet on stdin. It ends by printing the RADA_WEB_ARTEFACT path.
#
#   GH_TOKEN="$(gh auth token --user <account>)" fetch-web-artefact.sh <ssh-target> <owner/repo> <sha> <run-id>
set -euo pipefail

USAGE='usage: GH_TOKEN=... fetch-web-artefact.sh <ssh-target> <owner/repo> <sha> <run-id>'
TARGET="${1:?$USAGE}"
REPO="${2:?$USAGE}"
SHA="${3:?$USAGE}"
RUN="${4:?$USAGE}"
DIR=/opt/rada/web-artefact

die() { echo "fetch-web-artefact: $*" >&2; exit 1; }

[ -n "${GH_TOKEN:-}" ] || die "GH_TOKEN is not set; $USAGE"
[[ "$REPO" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]] || die "not an owner/repo: $REPO"
[[ "$SHA" =~ ^[0-9a-f]{40}$ ]] || die "the sha must be the full 40-character commit: $SHA"
[[ "$RUN" =~ ^[0-9]+$ ]] || die "not a run id: $RUN"

meta="$(gh api "repos/$REPO/actions/artifacts?name=rada-web-$SHA&per_page=100" \
  -q ".artifacts[] | select(.workflow_run.id == $RUN) | \"\(.id) \(.digest) \(.size_in_bytes) \(.workflow_run.head_sha) \(.expired)\"")"
read -r AID DIGEST SIZE HEAD EXPIRED <<<"$meta"
[[ "${AID:-}" =~ ^[0-9]+$ ]] || die "run $RUN in $REPO has no artefact rada-web-$SHA"
[ "$HEAD" = "$SHA" ] || die "artefact $AID was built from $HEAD, not $SHA"
[ "$EXPIRED" = false ] || die "artefact $AID has expired; rerun the run's frontend job"
[[ "$DIGEST" =~ ^sha256:[0-9a-f]{64}$ ]] || die "artefact $AID has no sha256 digest: $DIGEST"
echo "artefact $AID from run $RUN: $SIZE bytes, $DIGEST"

url="$(printf 'header = "Authorization: Bearer %s"\nheader = "Accept: application/vnd.github+json"\n' "$GH_TOKEN" \
  | curl -sS --proto '=https' --max-time 60 -o /dev/null -w '%{redirect_url}' --config - \
    "https://api.github.com/repos/$REPO/actions/artifacts/$AID/zip")"
case "$url" in https://*) ;; *) die "GitHub gave no https download URL for artefact $AID" ;; esac

{
  printf '%s\n' "$url"
  cat <<'REMOTE'
set -euo pipefail
sha="$1" digest="$2" dir="$3"
install -d -m 0700 "$dir"
rm -f "$dir"/*
printf 'url = "%s"\n' "$u" | curl -fsSL --proto =https --proto-redir =https --max-time 900 -o "$dir/web.zip" --config -
unset u
cd "$dir"
got="sha256:$(sha256sum web.zip | cut -d' ' -f1)"
if [ "$got" != "$digest" ]; then rm -f web.zip; echo "digest mismatch: the droplet's zip is $got" >&2; exit 4; fi
python3 -m zipfile -e web.zip .
rm -f web.zip
sha256sum -c "rada-web-$sha.tar.gz.sha256"
manifest="$(tar -tzf "rada-web-$sha.tar.gz" | awk '/(^|\/)MANIFEST$/ && !f {print; f = 1}')"
release="$(tar -xzOf "rada-web-$sha.tar.gz" "$manifest" | sed -n 's/^release=//p')"
[ "$release" = "$sha" ] || { echo "the artefact's MANIFEST names release $release, not $sha" >&2; exit 5; }
echo "RADA_WEB_ARTEFACT=$dir/rada-web-$sha.tar.gz"
REMOTE
} | ssh "$TARGET" "IFS= read -r u && export u && exec bash -s -- $SHA $DIGEST $DIR"
