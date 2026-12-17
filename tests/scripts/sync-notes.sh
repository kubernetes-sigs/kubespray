#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/../.."
workdir=$(mktemp -d)
trap 'rm -rf "$workdir"' EXIT
export workdir
export head_sha=aa1a17a68932b4cbdae65d2e94ca5e4efe99e5ad

# Stub both external commands so even --update runs entirely offline.
gh() {
  case "$1 $2" in
    "auth token") echo fake-token ;;
    "api repos/kubernetes-sigs/kubespray/commits/$expected_branch") echo "$head_sha" ;;
    "api repos/kubernetes-sigs/kubespray/compare/$expected_tag...$head_sha?per_page=1")
      echo '{"status":"ahead","commits":[{"sha":"first-sha"}]}' ;;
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
  [[ $* == *"--branch $expected_branch --start-sha first-sha --end-sha $head_sha --required-author= --dependencies=false"* ]] || return 1
  printf '%s\n' "$generated" > "${!#}"
}
export -f gh release-notes

export expected_branch=release-2.32 expected_tag=v2.32.1
export generated=$'## Changes by Kind\n\n- Fix `example` (#7)'
compare="[Compare v2.32.1 with aa1a17a68](https://github.com/kubernetes-sigs/kubespray/compare/v2.32.1...$head_sha)"
[[ $(scripts/sync-notes.sh v2.32.2) == "$compare"$'\n\n'"$generated" ]]
generated="### Uncategorized" scripts/sync-notes.sh v2.32.2 > "$workdir/notes" 2> "$workdir/log"
grep -q 'Uncategorized PRs' "$workdir/log"
grep -qx '### Uncategorized' "$workdir/notes"

export expected_branch=master expected_tag=v2.32.0 expected_title="Release Proposal v2.33.0"
start='<!-- release-changelog-start -->'
end='<!-- release-changelog-end -->'
prefix=$'- [x] Approved\n\n## Changelog\n\n## Highlights\nKeep this.\n\n'"$start"
suffix="$end"$'\n\n## Component Versions\nKeep this.'
export proposal="$prefix"$'\n[Compare v2.32.0 with abc123456](https://github.com/kubernetes-sigs/kubespray/compare/v2.32.0...abc123456)\n\nOld notes\n'"$suffix"
compare="[Compare v2.32.0 with aa1a17a68](https://github.com/kubernetes-sigs/kubespray/compare/v2.32.0...$head_sha)"
expected="$prefix"$'\n'"$compare"$'\n\n'"$generated"$'\n'"$suffix"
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
proposal="$prefix" reject "Expected one ordered pair"
proposal="$end"$'\n'"$start" reject "Expected one ordered pair"
proposal="$proposal"$'\n'"$end" reject "Expected one ordered pair"
expected_title="Release Proposal v2.32.2" reject "Expected an open issue"
state=closed reject "Expected an open issue"
generated="" reject "No release notes generated"
generated="$start" reject "reserved changelog marker"
concurrent_edit="New checklist entry" reject "Issue #42 changed"
