#!/usr/bin/env bash
# Sign a new version of SongToMIDI. GitHub runs this (.github/workflows/sign-release.yml) after a push to main that
# has a newer version than release/latest.json. It tags the commit (when the tag is not there yet), signs the tag with
# the private key in SONGTOMIDI_RELEASE_KEY, and pushes the tag and then release/ to main.
# Usage: tools/sign-release.sh <the commit with the new version>
set -euo pipefail
cd "$(dirname "$0")/.."

# All in one function: bash reads it whole before it runs, so the checkout of main below cannot change the running code.
main() {
  : "${SONGTOMIDI_RELEASE_KEY:?the secret SONGTOMIDI_RELEASE_KEY is not set (SECURITY.md 7)}"
  SHA="${1:?give the commit with the new version}"
  BRANCH="${SIGN_BRANCH:-main}"

  git fetch -q --tags origin "$BRANCH"
  git checkout -q -B "$BRANCH" "origin/$BRANCH"
  git merge-base --is-ancestor "$SHA" HEAD || { echo "$SHA is not on $BRANCH: nothing signed."; return 1; }
  CODE=0
  VERSION=$(python3 tools/release.py pending "$SHA" HEAD) || CODE=$?
  if [ "$CODE" = 3 ]; then
    echo "release/ on $BRANCH has this version or a newer one already: nothing to sign."
    return 0
  fi
  [ "$CODE" = 0 ] || return "$CODE"            # an error is not "nothing to sign"
  TAG="v$VERSION"
  if git rev-parse -q --verify "refs/tags/$TAG" >/dev/null; then
    git merge-base --is-ancestor "$TAG" HEAD || { echo "The tag $TAG is not on $BRANCH: nothing signed."; return 1; }
  else
    git tag "$TAG" "$SHA"
  fi

  KEY_DIR=$(umask 077 && mktemp -d)
  trap 'rm -rf "$KEY_DIR"' EXIT
  (umask 077 && printf '%s\n' "$SONGTOMIDI_RELEASE_KEY" > "$KEY_DIR/release.key")
  python3 tools/release.py sign --key "$KEY_DIR/release.key" --tag "$TAG"
  rm -rf "$KEY_DIR"

  git add release
  git -c user.name=drGrey32 -c user.email=74193751+drGrey32@users.noreply.github.com \
    commit -q -m "Release $TAG (signed by the GitHub workflow)"
  git push -q origin "refs/tags/$TAG"            # the tag first: the signed list on main points to its ZIP file
  for i in 1 2 3; do
    git push -q origin "HEAD:$BRANCH" && { echo "Signed and released $TAG."; return 0; }
    sleep $((i * 5))
    git fetch -q origin "$BRANCH" && git rebase -q "origin/$BRANCH"   # another push came first: release/ goes on top
  done
  echo "Could not push release/ to $BRANCH."
  return 1
}

main "$@"
