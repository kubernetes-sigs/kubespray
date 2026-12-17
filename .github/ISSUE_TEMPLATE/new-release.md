---
name: New Release
about: Propose and track a Kubespray release
title: Release Proposal vX.Y.Z
---

<!-- Replace the version placeholders in the title and body. Remove the steps that do not apply to this release. -->

I propose releasing Kubespray **vX.Y.Z**.

Are there any PRs we should merge before cutting the release? Please link them in the comments and flag any release blockers.

## Release Checklist

- [ ] Prepare the [changelog](#changelog), [component versions](#component-versions) and [contributions](#contributions) since the last release. Replace the marked sections below with the output of `scripts/sync-notes.sh vX.Y.Z`.
- [ ] At least one of the [approvers](https://github.com/kubernetes-sigs/kubespray/blob/master/OWNERS_ALIASES) must approve this release.
- [ ] **For major releases (`vX.Y.0`) only:** Keep Kubernetes binary checksums and per-minor component mappings for the [supported Kubernetes versions](https://github.com/kubernetes-sigs/kubespray/blob/master/RELEASE.md#majorminor-releases-and-milestones).
- [ ] **For major releases (`vX.Y.0`) only:** Remove hashes for [EOL Kubernetes versions](https://github.com/kubernetes/website/blob/main/content/en/releases/patch-releases.md) from the `*_checksums` variables.
- [ ] [Refresh the release notes](https://github.com/kubernetes-sigs/kubespray/blob/master/RELEASE.md#release-note-creation) for the release commit.
- [ ] Before tagging `vX.Y.Z`, run GitLab `daily-ci` for the release commit. Verify that the pipeline's commit SHA matches the release commit and review any jobs marked `allow_failure`.
  - GitLab pipeline:
- [ ] An approver creates a new [GitHub release](https://github.com/kubernetes-sigs/kubespray/releases/new) with the tag `vX.Y.Z` and the release notes.
- [ ] **For major releases (`vX.Y.0`) only:** An approver creates the `release-X.Y` branch.
- [ ] **For major releases (`vX.Y.0`) only:** Open a PR against `master` to bump `galaxy.yml` to `X.(Y+1).0`.
- [ ] **For minor releases (`Z > 0`) only:** Open a PR against `release-X.Y` to bump `galaxy.yml` to `X.Y.(Z+1)`.
- [ ] [Build, tag and push](https://github.com/kubernetes-sigs/kubespray/blob/master/RELEASE.md#container-image-creation) `quay.io/kubespray/kubespray:vX.Y.Z`.
- [ ] Send an announcement email to `sig-cluster-lifecycle@kubernetes.io` with the subject `[ANNOUNCE] Kubespray vX.Y.Z is released`.
- [ ] Update the `#kubespray` Slack channel topic with `vX.Y.Z is released! | ...`.
- [ ] Create or update the Kubernetes upgrade and [conformance](https://github.com/cncf/k8s-conformance) tracking issues.
- [ ] Close this issue.

## Changelog

<!-- Add release highlights here if applicable. -->

<!-- release-changelog-start -->

<!-- release-changelog-end -->

## Component Versions

<!-- release-components-start -->

<!-- release-components-end -->

## Contributions

<!-- release-contributions-start -->

<!-- release-contributions-end -->
