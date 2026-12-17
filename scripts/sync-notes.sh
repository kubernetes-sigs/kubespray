#!/usr/bin/env bash
set -euo pipefail

die() {
  echo "$*" >&2
  exit 1
}

version=${1:-}
issue=${2:-}
usage="Usage: $0 vX.Y.Z [ISSUE_NUMBER [--update]]"
[[ $# -le 3 && ( $# -lt 3 || $3 == --update ) ]] || die "$usage"
[[ $# -lt 2 || $issue =~ ^[1-9][0-9]*$ ]] || die "$usage"
[[ $version =~ ^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]] || die "$usage"
major=${BASH_REMATCH[1]}
minor=${BASH_REMATCH[2]}
patch=${BASH_REMATCH[3]}
repo=kubernetes-sigs/kubespray

if (( patch == 0 )); then
  (( minor > 0 )) || die "Cannot infer the previous release for $version"
  previous="v$major.$((minor - 1)).0"
  branch=master
else
  previous="v$major.$minor.$((patch - 1))"
  branch="release-$major.$minor"
fi

read_issue() {
  gh api "repos/$repo/issues/$issue" | jq -ej --arg title "Release Proposal $version" '
    if .state == "open" and .title == $title and (has("pull_request") | not)
    then .body
    else error("Expected an open issue titled " + $title)
    end'
}

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
if [[ -n $issue ]]; then
  read_issue > "$tmp/original"
fi

# The generator includes the starting commit, so skip the previous tag itself.
end=$(gh api "repos/$repo/commits/$branch" --jq .sha)
start=$(gh api "repos/$repo/compare/$previous...$end?per_page=1" | jq -er '
  if .status == "ahead" then .commits[0].sha
  else error("Expected new commits since the previous release")
  end')
echo "Generating notes for $version: $previous...$end ($branch)" >&2
GITHUB_TOKEN=$(gh auth token --hostname github.com)
export GITHUB_TOKEN
release-notes generate --org kubernetes-sigs --repo kubespray --branch "$branch" \
  --start-sha "$start" --end-sha "$end" --required-author="" --dependencies=false \
  --output "$tmp/notes"

grep -q '[^[:space:]]' "$tmp/notes" || die "No release notes generated"
if grep -qE '<!-- release-changelog-(start|end) -->' "$tmp/notes"; then
  die "Generated notes contain a reserved changelog marker"
fi
if grep -q '^### Uncategorized[[:space:]]*$' "$tmp/notes"; then
  echo "Uncategorized PRs found. Check their kind/* labels and regenerate the notes." >&2
fi

{
  printf '[Compare %s with %.9s](https://github.com/%s/compare/%s...%s)\n\n' "$previous" "$end" "$repo" "$previous" "$end"
  cat "$tmp/notes"
} > "$tmp/changelog"

if [[ -z $issue ]]; then
  cat "$tmp/changelog"
  exit 0
fi

# Match whole marker lines and leave all other text, including line endings, intact.
jq -Rsj --rawfile notes "$tmp/changelog" '
  split("\n") as $lines |
  ($lines | map(rtrimstr("\r"))) as $text |
  ($text | indices("<!-- release-changelog-start -->")) as $start |
  ($text | indices("<!-- release-changelog-end -->")) as $end |
  if ($start | length) != 1 or ($end | length) != 1 or $start[0] >= $end[0]
  then error("Expected one ordered pair of release-changelog-start/end markers")
  else
    ($lines[$start[0]] | if endswith("\r") then "\r" else "" end) as $cr |
    ($notes | sub("[\r\n]+$"; "") | split("\n") | map(rtrimstr("\r") + $cr)) as $new |
    ($lines[:$start[0]+1] + $new + $lines[$end[0]:]) | join("\n")
  end' "$tmp/original" > "$tmp/updated"

if [[ ${3:-} != --update ]]; then
  cat "$tmp/updated"
elif cmp -s "$tmp/original" "$tmp/updated"; then
  echo "Issue #$issue is already up to date." >&2
else
  read_issue > "$tmp/current"
  cmp -s "$tmp/original" "$tmp/current" || die "Issue #$issue changed. Preview it again before updating."
  gh issue edit "$issue" --repo "$repo" --body-file "$tmp/updated"
fi
