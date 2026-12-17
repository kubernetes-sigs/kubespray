#!/usr/bin/env bash
set -euo pipefail

die() {
  echo "$*" >&2
  exit 1
}

version=${1:-}
usage="Usage: $0 vX.Y.Z [ISSUE_NUMBER [--update]] [--end-sha SHA]"
[[ $version =~ ^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]] || die "$usage"
major=${BASH_REMATCH[1]}
minor=${BASH_REMATCH[2]}
patch=${BASH_REMATCH[3]}
repo=kubernetes-sigs/kubespray
shift

issue=
end_sha=
update=false
while (( $# )); do
  case $1 in
    --end-sha)
      [[ -z $end_sha && ${2:-} =~ ^[[:xdigit:]]{7,40}$ ]] || die "$usage"
      end_sha=$2
      shift
      ;;
    --update)
      [[ -n $issue && $update == false ]] || die "$usage"
      update=true
      ;;
    *)
      [[ -z $issue && $1 =~ ^[1-9][0-9]*$ ]] || die "$usage"
      issue=$1
      ;;
  esac
  shift
done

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
if [[ -z $issue ]]; then
  sed -n '/^<!-- release-changelog-start -->$/,/^<!-- release-contributions-end -->$/p' \
    .github/ISSUE_TEMPLATE/new-release.md > "$tmp/original"
else
  read_issue > "$tmp/original"
fi

if [[ -z $end_sha ]]; then
  end=$(gh api "repos/$repo/commits/$branch" --jq .sha)
else
  # Resolve abbreviated SHAs and reject commits outside the release branch.
  end=$(gh api "repos/$repo/compare/$end_sha...$branch?per_page=1" |
    jq -er 'select(.status == "ahead" or .status == "identical") | .base_commit.sha') ||
    die "Expected a commit on $branch: $end_sha"
fi
comparison=$(gh api "repos/$repo/compare/$previous...$end?per_page=100" --paginate | jq -ces '
  .[0] as $page | [.[].commits[]] as $commits |
  if $page.status != "ahead" then error("Expected new commits since the previous release")
  elif ($commits | length) != $page.total_commits then error("Incomplete commit history")
  # GitHub lists the Kubernetes cherry-pick robot as a regular user.
  else {base: $page.base_commit.sha, first: $commits[0].sha,
        authors: ([$commits[].author | select(.type == "User" and .login != "k8s-infra-cherrypick-robot") | .login]
                  | unique_by(ascii_downcase))}
  end')
base=$(jq -er '.base' <<< "$comparison")

# Reuse the list rendered by propagate_ansible_variables.yml at the release SHA.
# Relative documentation links need a repository URL in issues and releases.
git show "$end:README.md" | awk -v base="https://github.com/$repo/blob/$end/" '
  { sub(/\r$/, "") }
  $0 == "<!-- BEGIN ANSIBLE MANAGED BLOCK -->" { starts++; next }
  $0 == "<!-- END ANSIBLE MANAGED BLOCK -->" { ends++; next }
  starts && !ends {
    if (/^  - \[/) count++
    gsub(/\]\(docs\//, "](" base "docs/")
    body = body $0 "\n"
  }
  END {
    if (starts != 1 || ends != 1 || !count) exit 1
    sub(/^\n+/, "", body)
    sub(/\n+$/, "", body)
    print "<details>"
    printf "<summary>View all %d component versions</summary>\n\n", count
    print body "\n\n</details>"
  }
' > "$tmp/components" || die "Expected one non-empty component list in $end:README.md"

# Older generators include the start commit and filter by author. Newer ones
# walk local first parents up to, but not including, the previous tag.
help=$(release-notes generate --help)
if [[ $help == *--required-author* ]]; then
  start=$(jq -er '.first' <<< "$comparison")
  generator_args=(--required-author="")
else
  start=$base
  repo_path=$(git rev-parse --git-common-dir)
  # go-git rejects extensions.worktreeConfig. Give it just the commit history.
  if git config --local --get extensions.worktreeConfig > /dev/null; then
    repo_path="$tmp/history.git"
    git --git-dir="$repo_path" init --quiet --bare
    git rev-list "$end" | git pack-objects --quiet --stdout |
      git --git-dir="$repo_path" index-pack --stdin > /dev/null
  fi
  generator_args=(--repo-path "$repo_path")
fi
echo "Generating notes for $version: $previous...$end ($branch)" >&2
GITHUB_TOKEN=$(gh auth token --hostname github.com)
export GITHUB_TOKEN
release-notes generate --org kubernetes-sigs --repo kubespray --branch "$branch" \
  --start-sha "$start" --end-sha "$end" "${generator_args[@]}" --dependencies=false \
  --output "$tmp/notes"

grep -q '[^[:space:]]' "$tmp/notes" || die "No release notes generated"
if grep -qE '<!-- release-(changelog|components|contributions)-(start|end) -->' "$tmp/notes" "$tmp/components"; then
  die "Generated notes contain a reserved release marker"
fi
if grep -q '^### Uncategorized[[:space:]]*$' "$tmp/notes"; then
  echo "Uncategorized PRs found. Check their kind/* labels and regenerate the notes." >&2
fi

{
  printf '[Compare %s with %.9s](https://github.com/%s/compare/%s...%s)\n\n' "$previous" "$end" "$repo" "$previous" "$end"
  cat "$tmp/notes"
} > "$tmp/changelog"

# Count squash and merge PRs once, but credit authors from the full comparison.
prs=$(git log --first-parent --format=%s "$base..$end" |
  awk '/^Merge pull request #[0-9]+ / || /\(#[0-9]+\)$/ { n++ } END { print n+0 }')
jq -r '.authors[]' <<< "$comparison" | while read -r login; do
  gh api "repos/$repo/commits?sha=$base&author=$login&per_page=1" |
    jq -ce --arg name "@$login" '{name: $name, new: (length == 0)}'
done | jq -rs --arg previous "$previous" --argjson prs "$prs" '
  def count($n; $noun): "**\($n) \($noun)\(if $n == 1 then "" else "s" end)**";
  def names:
    map(.name) | if length < 3 then join(" and ") else (.[:-1] | join(", ")) + ", and " + .[-1] end;
  map(select(.new)) as $new | map(select(.new | not)) as $returning |
  [
    ("Since \($previous), we merged \(count($prs; "PR"))" +
     (if length > 0 then " with contributions from \(count(length; "community member"))" else "" end) + "."),
    ($returning | select(length > 0) | "Thank you to \(names) for your continued contributions."),
    ($new | select(length > 0) | "A special welcome and thank you to our \(count(length; "first-time contributor")): \(names)!")
  ] | join("\n\n")' > "$tmp/contributions"

# Match whole marker lines and leave all other text, including line endings, intact.
jq -Rsj --rawfile notes "$tmp/changelog" --rawfile components "$tmp/components" --rawfile contributions "$tmp/contributions" '
  split("\n") as $lines |
  ($lines | map(rtrimstr("\r"))) as $text |
  def marker($name):
    ($text | indices("<!-- release-\($name) -->")) as $positions |
    if ($positions | length) == 1 then $positions[0]
    else error("Expected exactly one release-\($name) marker") end;
  def section($start; $content):
    ($lines[$start] | if endswith("\r") then "\r" else "" end) as $cr |
    ($content | sub("[\r\n]+$"; "") | split("\n") | map(rtrimstr("\r") + $cr));
  marker("changelog-start") as $a |
  marker("changelog-end") as $b |
  marker("components-start") as $c |
  marker("components-end") as $d |
  marker("contributions-start") as $e |
  marker("contributions-end") as $f |
  if $a < $b and $b < $c and $c < $d and $d < $e and $e < $f then
    ($lines[:$a+1] + section($a; $notes) + $lines[$b:$c+1] +
     section($c; $components) + $lines[$d:$e+1] +
     section($e; $contributions) + $lines[$f:]) | join("\n")
  else
    error("Expected release markers in template order")
  end' "$tmp/original" > "$tmp/updated"

if [[ $update == false ]]; then
  cat "$tmp/updated"
elif cmp -s "$tmp/original" "$tmp/updated"; then
  echo "Issue #$issue is already up to date." >&2
else
  read_issue > "$tmp/current"
  cmp -s "$tmp/original" "$tmp/current" || die "Issue #$issue changed. Preview it again before updating."
  gh issue edit "$issue" --repo "$repo" --body-file "$tmp/updated"
fi
