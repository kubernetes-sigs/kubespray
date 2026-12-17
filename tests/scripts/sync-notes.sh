#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/../.."
workdir=$(mktemp -d)
trap 'rm -rf "$workdir"' EXIT
export workdir

# Use a separate release tree so reading the working copy cannot pass.
repo="$workdir/release"
git init -q "$repo"
release_tree() {
  printf '%s\n' '## Supported Components' "$@" '## Requirements' > "$repo/README.md"
  git -C "$repo" add README.md
  git -C "$repo" write-tree
}
begin='<!-- BEGIN ANSIBLE MANAGED BLOCK -->'
finish='<!-- END ANSIBLE MANAGED BLOCK -->'
list='- Core
  - [kubernetes](https://kubernetes.io) 1.36.4
  - [cri-o](https://cri-o.io) 1.36.5 (see [CRI-O Note](docs/CRI/cri-o.md))
- Application
  - [example](https://example.org) 2.0.0'
tree=$(release_tree "$begin" '' "$list" '' "$finish")
git -C "$repo" config user.name Test
git -C "$repo" config user.email test@example.org
tag_sha=$(git -C "$repo" commit-tree "$tree" -m 'Previous release')
head_sha=$(git -C "$repo" commit-tree "$tree" -p "$tag_sha" -m 'Release candidate')
empty_sha=$(release_tree "$begin" '' "$finish")
incomplete_sha=$(release_tree "$begin" "$list")
duplicate_sha=$(release_tree "$begin" "$list" "$finish" "$begin" "$list" "$finish")
export tag_sha head_sha GIT_DIR="$repo/.git"

# Stub both external commands so even --update runs entirely offline.
gh() {
  case "$1 $2" in
    "auth token") echo fake-token ;;
    "api repos/kubernetes-sigs/kubespray/commits/$expected_branch") echo "$head_sha" ;;
    "api repos/kubernetes-sigs/kubespray/compare/$expected_tag...$head_sha?per_page=1")
      printf '{"status":"ahead","base_commit":{"sha":"%s"},"commits":[{"sha":"first-sha"}]}\n' "$tag_sha" ;;
    "api repos/kubernetes-sigs/kubespray/issues/42")
      if [[ -e $workdir/read ]]; then
        proposal+=${concurrent_edit:-}
      fi
      touch "$workdir/read"
      jq -n --arg title "$expected_title" --arg body "$proposal" --arg state "${state:-open}" \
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
    return 0
  fi
  if [[ -n ${legacy:-} ]]; then
    [[ $* == *"--branch $expected_branch --start-sha first-sha --end-sha $head_sha --required-author= --dependencies=false"* ]] || return 1
  else
    [[ $* == *"--branch $expected_branch --start-sha $tag_sha --end-sha $head_sha --repo-path "*" --dependencies=false"* ]] || return 1
    local path
    while [[ $1 != --repo-path ]]; do shift; done
    path=$2
    if git --git-dir="$path" config --local --get extensions.worktreeConfig; then return 1; fi
    git --git-dir="$path" merge-base --is-ancestor "$tag_sha" "$head_sha" || return 1
  fi
  printf '%s\n' "$generated" > "${!#}"
}
export -f gh release-notes

export expected_branch=release-2.32 expected_tag=v2.32.1
export generated=$'## Changes by Kind\n\n- Fix `example` (#7)'
start='<!-- release-changelog-start -->'
end='<!-- release-changelog-end -->'
components_start='<!-- release-components-start -->'
components_end='<!-- release-components-end -->'
compare="[Compare v2.32.1 with ${head_sha:0:9}](https://github.com/kubernetes-sigs/kubespray/compare/v2.32.1...$head_sha)"
components="<details>
<summary>View all 3 component versions</summary>

- Core
  - [kubernetes](https://kubernetes.io) 1.36.4
  - [cri-o](https://cri-o.io) 1.36.5 (see [CRI-O Note](https://github.com/kubernetes-sigs/kubespray/blob/$head_sha/docs/CRI/cri-o.md))
- Application
  - [example](https://example.org) 2.0.0

</details>"
notes=$(scripts/sync-notes.sh v2.32.2)
[[ $notes == "$start"$'\n'"$compare"$'\n\n'"$generated"$'\n'"$end"$'\n\n## Component Versions\n\n'"$components_start"$'\n'"$components"$'\n'"$components_end" ]]
[[ $(legacy=1 scripts/sync-notes.sh v2.32.2) == "$notes" ]]
git config --local extensions.worktreeConfig true
[[ $(scripts/sync-notes.sh v2.32.2) == "$notes" ]]
git config --local --unset extensions.worktreeConfig
generated="### Uncategorized" scripts/sync-notes.sh v2.32.2 > "$workdir/notes" 2> "$workdir/log"
grep -q 'Uncategorized PRs' "$workdir/log"
grep -qx '### Uncategorized' "$workdir/notes"

export expected_branch=master expected_tag=v2.32.0 expected_title="Release Proposal v2.33.0"
prefix=$'- [x] Approved\n\n## Changelog\n\n## Highlights\nKeep this.\n\n'"$start"
middle="$end"$'\n\n## Component Versions\nKeep this.\n\n'"$components_start"
suffix="$components_end"$'\n\n## Contributions\nKeep this too.'
export proposal="$prefix"$'\nOld notes\n'"$middle"$'\nOld versions\n'"$suffix"
compare="[Compare v2.32.0 with ${head_sha:0:9}](https://github.com/kubernetes-sigs/kubespray/compare/v2.32.0...$head_sha)"
expected="$prefix"$'\n'"$compare"$'\n\n'"$generated"$'\n'"$middle"$'\n'"$components"$'\n'"$suffix"
[[ $(scripts/sync-notes.sh v2.33.0 42) == "$expected" && ! -e $workdir/written ]]
[[ $(proposal="${proposal//$'\n'/$'\r\n'}" scripts/sync-notes.sh v2.33.0 42) == "${expected//$'\n'/$'\r\n'}" ]]
scripts/sync-notes.sh v2.33.0 42 --update
cmp "$workdir/written" <(printf '%s' "$expected")
rm "$workdir/written"
proposal="$expected" scripts/sync-notes.sh v2.33.0 42 --update
[[ ! -e $workdir/written ]]

reject() {
  rm -f "$workdir/read"
  if scripts/sync-notes.sh v2.33.0 42 --update 2> "$workdir/log"; then
    echo "Expected sync to fail" >&2
    exit 1
  fi
  grep -Fq "$1" "$workdir/log"
  [[ ! -e $workdir/written ]]
}
proposal="$prefix" reject "Expected exactly one release-changelog-end"
proposal="$proposal"$'\n'"$end" reject "Expected exactly one release-changelog-end"
proposal="$prefix"$'\n'"$end" reject "Expected exactly one release-components-start"
proposal="$proposal"$'\n'"$components_end" reject "Expected exactly one release-components-end"
proposal="$prefix"$'\n'"$components_start"$'\n'"$end"$'\n'"$suffix" reject "in template order"
head_sha="$empty_sha" reject "Expected one non-empty component list"
head_sha="$incomplete_sha" reject "Expected one non-empty component list"
head_sha="$duplicate_sha" reject "Expected one non-empty component list"
expected_title="Release Proposal v2.32.2" reject "Expected an open issue"
state=closed reject "Expected an open issue"
generated="" reject "No release notes generated"
generated="$start" reject "reserved release marker"
generated="$components_end" reject "reserved release marker"
concurrent_edit="New checklist entry" reject "Issue #42 changed"
