# Release Process

The Kubespray Project is released on an as-needed basis. [Open a release proposal](https://github.com/kubernetes-sigs/kubespray/issues/new?template=new-release.md) and follow the [release checklist](.github/ISSUE_TEMPLATE/new-release.md#release-checklist) in the issue.

We announce each release on the [SIG Cluster Lifecycle mailing list](https://groups.google.com/a/kubernetes.io/g/sig-cluster-lifecycle) and in the `#kubespray` Slack channel topic.

## Major/minor releases and milestones

* For major releases (vX.Y) Kubespray maintains one branch (`release-X.Y`). Minor releases (vX.Y.Z) are available only as tags.

* Security patches and bugs might be backported.

* Fixes for major releases (vX.Y) and minor releases (vX.Y.Z) are delivered
  via maintenance releases (vX.Y.Z) and assigned to the corresponding open
  [GitHub milestone](https://github.com/kubernetes-sigs/kubespray/milestones).
  That milestone remains open for the major/minor releases support lifetime,
  which ends once the milestone is closed. Then only a next major or minor release
  can be done.

* Kubespray major and minor releases support the default `kube_version` major/minor and
  the two previous Kubernetes minor versions when their Kubernetes binary checksums and
  required per-minor component mappings are present. Other component versions are supported
  only when selected by the corresponding version mappings; a checksum entry alone does not
  imply support.
  The oldest `kubelet_checksums` entry determines `kube_version_min_required`.

* There is no unstable releases and no APIs, thus Kubespray doesn't follow
  [semver](https://semver.org/). Every version describes only a stable release.
  Breaking changes, if any introduced by changed defaults or non-contrib ansible roles'
  playbooks, shall be described in the release notes. Other breaking changes, if any in
  the contributed addons or bound versions of Kubernetes and other components, are
  considered out of Kubespray scope and are up to the components' teams to deal with and
  document.

* Minor releases can change components' versions, but not the major `kube_version`.
  Greater `kube_version` requires a new major or minor release. For example, if Kubespray v2.0.0
  is bound to `kube_version: 1.4.x`, `calico_version: 0.22.0`, `etcd_version: 3.0.6`,
  then Kubespray v2.1.0 may be bound to only minor changes to `kube_version`, like v1.5.1
  and *any* changes to other components, like etcd v4, or calico 1.2.3.
  And Kubespray v3.x.x shall be bound to `kube_version: 2.x.x` respectively.

## Release note creation

Fetch the previous tag and the latest commits on `master` (new series) or `release-X.Y` (patch release). Run [sync-notes.sh](scripts/sync-notes.sh) from the repository root with `gh` (authenticated), `jq`, and [release-notes](https://github.com/kubernetes/release/blob/master/cmd/release-notes/README.md) v0.21.0 or later. Earlier versions select commits by date and can include changes outside the release range.

```shell
scripts/sync-notes.sh vX.Y.Z                        # Generate the changelog, component versions and contributions
scripts/sync-notes.sh vX.Y.Z ISSUE_NUMBER           # Preview the updated issue
scripts/sync-notes.sh vX.Y.Z ISSUE_NUMBER --update  # Replace all three marked sections
```

By default, the script uses the latest commit on the release's source branch. Append `--end-sha <SHA>` to any command to use a specific commit, such as the one tested by `daily-ci`. The script copies [Supported Components](README.md#supported-components) from that commit's README.

The contributor list includes GitHub users who authored commits since the previous tag, even if their PRs have no release note. The script excludes bots and welcomes authors with no commits in the previous tag's history as first-time contributors.

Verify that the printed SHA matches the release commit. Keep manual additions outside the markers. If any PRs appear under `Uncategorized`, add the appropriate `kind/*` labels and regenerate the notes.

## Container image creation

The container image `quay.io/kubespray/kubespray:vX.Y.Z` can be created from Dockerfile of the kubespray root directory:

```shell
cd kubespray/
nerdctl build -t quay.io/kubespray/kubespray:vX.Y.Z .
nerdctl push quay.io/kubespray/kubespray:vX.Y.Z
```

Please note that the above operation requires the permission to push container images into quay.io/kubespray/.
If you don't have the permission, please ask it on the #kubespray-dev channel.
