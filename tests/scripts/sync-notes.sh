#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/../.."
workdir=$(mktemp -d)
trap 'rm -rf "$workdir"' EXIT
export workdir

# Keep the release README independent of the working copy.
repo="$workdir/release"
git init -q "$repo"
git -C "$repo" config user.name Test
git -C "$repo" config user.email test@example.org
tag_sha=$(git -C "$repo" commit-tree "$(git -C "$repo" write-tree)" -m 'Previous release')
printf '%s\n' '<!-- BEGIN ANSIBLE MANAGED BLOCK -->' '- Core' \
  '  - [kubernetes](https://kubernetes.io) 1.36.4' \
  '  - [cri-o](https://cri-o.io) 1.36.5 (see [CRI-O Note](docs/CRI/cri-o.md))' \
  '<!-- END ANSIBLE MANAGED BLOCK -->' > "$repo/README.md"
git -C "$repo" add README.md
tree=$(git -C "$repo" write-tree)
head_sha=$(git -C "$repo" commit-tree "$tree" -p "$tag_sha" -m 'Release candidate (#7)')
export tag_sha head_sha GIT_DIR="$repo/.git"

# Stub GitHub and the generator so even --update runs offline.
gh() {
  local api="api repos/kubernetes-sigs/kubespray"
  case "$1 $2" in
    "auth token") echo fake-token ;;
    "$api/commits/release-2.32") echo "$head_sha" ;;
    "$api/compare/${head_sha:0:9}...master?per_page=1")
      printf '{"status":"%s","base_commit":{"sha":"%s"}}\n' "${status:-ahead}" "$head_sha" ;;
    "$api/compare/$expected_tag...$head_sha?per_page=100")
      [[ $3 == --paginate ]] || return 1
      printf '{"status":"ahead","base_commit":{"sha":"%s"},"total_commits":%s,"commits":[{"sha":"first-sha","author":{"type":"User","login":"Alex"}}]}\n' "$tag_sha" "${total:-5}"
      echo '{"commits":[{"author":{"type":"Bot","login":"ci"}},{"author":{"type":"User","login":"k8s-infra-cherrypick-robot"}},
                        {"author":{"type":"User","login":"Alex"}},{"author":{"type":"User","login":"Sam"}}]}' ;;
    "$api/commits?sha=$tag_sha&author=Alex&per_page=1") echo '[{}]' ;;
    "$api/commits?sha=$tag_sha&author=Sam&per_page=1") echo '[]' ;;
    "$api/issues/42")
      if [[ -e $workdir/read ]]; then proposal+=${concurrent_edit:-}; fi
      touch "$workdir/read"
      jq -n --arg title "${title:-Release Proposal v2.33.0}" --arg body "$proposal" --arg state "${state:-open}" \
        '{title: $title, state: $state, body: $body}' ;;
    "issue edit")
      [[ $3 == 42 && $4 == --repo && $5 == kubernetes-sigs/kubespray && $6 == --body-file ]] || return 1
      cp "$7" "$workdir/written" ;;
    *) echo "Unexpected gh call: $*" >&2; return 1 ;;
  esac
}

release-notes() {
  if [[ $* == "generate --help" ]]; then
    echo "--repo-path ${legacy:+--required-author}"
    return
  fi
  [[ $* == *"--branch $expected_branch "*"--end-sha $head_sha "* ]] || return 1
  if [[ -n ${legacy:-} ]]; then
    [[ $* == *"--start-sha first-sha "* && $* == *" --required-author= "* ]] || return 1
  else
    [[ $* == *"--start-sha $tag_sha "*" --repo-path "* && $* != *--required-author* ]] || return 1
    while [[ $1 != --repo-path ]]; do shift; done
    if git --git-dir="$2" config --local --get extensions.worktreeConfig; then return 1; fi
    git --git-dir="$2" merge-base --is-ancestor "$tag_sha" "$head_sha" || return 1
  fi
  printf '%s\n' "$generated" > "${!#}"
}
export -f gh release-notes

export expected_branch=release-2.32 expected_tag=v2.32.1
export generated='- Old notes (#7)'
notes=$(scripts/sync-notes.sh v2.32.2)
[[ $notes == *"/compare/$expected_tag...$head_sha)"*"$generated"* ]]
[[ $notes == *"## Component Versions"*"View all 2 component versions"* ]]
[[ $notes == *"https://github.com/kubernetes-sigs/kubespray/blob/$head_sha/docs/CRI/cri-o.md"* ]]
[[ $notes == *"## Contributions"*"Since $expected_tag, "*"**1 PR**"*"**2 community members**"* ]]
[[ $notes == *"Thank you to @Alex for your continued contributions."*"**1 first-time contributor**: @Sam!"* ]]
[[ $(legacy=1 scripts/sync-notes.sh v2.32.2) == "$notes" ]]

export expected_branch=master expected_tag=v2.32.0 generated='- New notes (#8)'
sync_issue() {
  scripts/sync-notes.sh v2.33.0 42 --end-sha "${head_sha:0:9}" "$@"
}

export proposal="- [x] Approved
${notes/1.36.5/Old version}
## Installation and Upgrades"
preview=$(sync_issue)
[[ ! -e $workdir/written && $preview == "- [x] Approved"*"$generated"*"1.36.5"*"Since $expected_tag, "*"## Installation and Upgrades" ]]
[[ $preview != *Old* && $preview == *"/compare/$expected_tag...$head_sha)"* ]]
[[ $(proposal="${proposal//$'\n'/$'\r\n'}" sync_issue) == "${preview//$'\n'/$'\r\n'}" ]]
git config --local extensions.worktreeConfig true
status=identical sync_issue --update
cmp "$workdir/written" <(printf '%s' "$preview")
git config --local --unset extensions.worktreeConfig
rm "$workdir/written"
proposal="$preview" sync_issue --update
[[ ! -e $workdir/written ]]
generated="### Uncategorized" sync_issue > /dev/null 2> "$workdir/log"
grep -q 'Uncategorized PRs' "$workdir/log"

reject() {
  rm -f "$workdir/read"
  if sync_issue --update "${@:2}" 2> "$workdir/log"; then
    echo "Expected sync to fail" >&2
    exit 1
  fi
  grep -Fq "$1" "$workdir/log"
  [[ ! -e $workdir/written ]]
}
start='<!-- release-changelog-start -->'
end='<!-- release-components-end -->'
contributions='<!-- release-contributions-end -->'
reject "Usage:" --end-sha abc1234
status=diverged reject "Expected a commit on master"
total=6 reject "Incomplete commit history"
head_sha="$tag_sha" reject "Expected one non-empty component list"
proposal="${proposal/"$end"/}" reject "Expected exactly one release-components-end"
proposal="${proposal/"$contributions"/}" reject "Expected exactly one release-contributions-end"
proposal="$proposal"$'\n'"$start" reject "Expected exactly one release-changelog-start"
proposal="${proposal/"$start"/}"$'\n'"$start" reject "in template order"
title="Release Proposal v2.32.2" reject "Expected an open issue"
state=closed reject "Expected an open issue"
generated="" reject "No release notes generated"
generated="$start" reject "reserved release marker"
generated="$end" reject "reserved release marker"
generated="$contributions" reject "reserved release marker"
concurrent_edit="New checklist entry" reject "Issue #42 changed"
