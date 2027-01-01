# MetalLB

MetalLB hooks into your Kubernetes cluster, and provides a network load-balancer implementation.
It allows you to create Kubernetes services of type "LoadBalancer" in clusters that don't run on a cloud provider, and thus cannot simply hook into 3rd party products to provide load-balancers.
The default operating mode of MetalLB is in ["Layer2"](https://metallb.universe.tf/concepts/layer2/) but it can also operate in ["BGP"](https://metallb.universe.tf/concepts/bgp/) mode.

Kubespray deploys MetalLB 0.16.2 from the upstream `metallb-native.yaml` manifest, which retains the native BGP implementation as the speaker backend. Since MetalLB 0.16.0, upstream's default and feature-focused BGP backend is [FRR-K8s](https://metallb.universe.tf/configuration/frr-k8s/). New BGP features, such as AS-path prepending, are added only to that backend. Enabling FRR-K8s requires deploying the separate upstream `metallb-frr-k8s.yaml` manifest (which adds four `frrk8s.metallb.io` CRDs and the `frr-k8s` and `frr` images) and is tracked as a separate change.

## Prerequisites

If you already run MetalLB 0.13.x, [check your speaker nodes and address pools before upgrading](#upgrading-from-metallb-013x).

You have to configure arp_ignore and arp_announce to avoid answering ARP queries from kube-ipvs0 interface for MetalLB to work.

```yaml
kube_proxy_strict_arp: true
```

## Install

You have to explicitly enable the MetalLB extension.

```yaml
metallb_enabled: true
metallb_speaker_enabled: true
```

By default, MetalLB resources are deployed into the `metallb-system` namespace. You can override this namespace using a variable.

```yaml
metallb_namespace: woodenlb-system
```

By default only the MetalLB BGP speaker is allowed to run on control plane nodes. If you have a single node cluster or a cluster where control plane are also worker nodes you may need to enable tolerations for the MetalLB controller:

```yaml
metallb_config:
  controller:
    nodeselector:
      kubernetes.io/os: linux
    tolerations:
    - key: "node-role.kubernetes.io/control-plane"
      operator: "Equal"
      value: ""
      effect: "NoSchedule"
```

If you'd like to set additional nodeSelector and tolerations values, you can do so in the following fashion:

```yaml
metallb_config:
  controller:
    nodeselector:
      kubernetes.io/os: linux
    tolerations:
    - key: "node-role.kubernetes.io/control-plane"
      operator: "Equal"
      value: ""
      effect: "NoSchedule"
  speaker:
    nodeselector:
      kubernetes.io/os: linux
    tolerations:
    - key: "node-role.kubernetes.io/control-plane"
      operator: "Equal"
      value: ""
      effect: "NoSchedule"
```

## Pools

First you need to specify all of the pools you are going to use:

```yaml
metallb_config:

  address_pools:

    primary:
      ip_range:
        - 192.0.1.0-192.0.1.254

    pool1:
      ip_range:
        - 192.0.2.1-192.0.2.1
      auto_assign: false # When set to false, you need to explicitly set the loadBalancerIP in the service!

    pool2:
      ip_range:
        - 192.0.3.0/24
      avoid_buggy_ips: true # When set to true, .0 and .255 addresses will be avoided.
```

## Layer2 Mode

Pools that need to be configured in layer2 mode, need to be specified in a list:

```yaml
metallb_config:

  layer2:
    - primary
```

## BGP Mode

When operating in BGP Mode MetalLB needs to have defined upstream peers and link the pool(s) specified above to the correct peer:

```yaml
metallb_config:

  layer3:
    defaults:

      peer_port: 179 # The TCP port to talk to. Defaults to 179, you shouldn't need to set this in production.
      hold_time: 120s # Requested BGP hold time, per RFC4271.

    communities:
      vpn-only: "1234:1"
      NO_ADVERTISE: "65535:65282"

    metallb_peers:

        peer1:
          peer_address: 192.0.2.1
          peer_asn: 64512
          my_asn: 4200000000
          communities:
            - vpn-only
          address_pool:
            - pool1

          # (optional) The source IP address to use when establishing the BGP session. In most cases the source-address field should only be used with per-node peers, i.e. peers with node selectors which select only one node. CURRENTLY NOT SUPPORTED
          source_address: 192.0.2.2

          # (optional) The router ID to use when connecting to this peer. Defaults to the node IP address.
          # Generally only useful when you need to peer with another BGP router running on the same machine as MetalLB.
          router_id: 1.2.3.4

          # (optional) Password for TCPMD5 authenticated BGP sessions offered by some peers.
          password: "changeme"

        peer2:
          peer_address: 192.0.2.2
          peer_asn: 64513
          my_asn: 4200000000
          communities:
            - NO_ADVERTISE
          address_pool:
            - pool2

          # (optional) The source IP address to use when establishing the BGP session. In most cases the source-address field should only be used with per-node peers, i.e. peers with node selectors which select only one node. CURRENTLY NOT SUPPORTED
          source_address: 192.0.2.1

          # (optional) The router ID to use when connecting to this peer. Defaults to the node IP address.
          # Generally only useful when you need to peer with another BGP router running on the same machine as MetalLB.
          router_id: 1.2.3.5

          # (optional) Password for TCPMD5 authenticated BGP sessions offered by some peers.
          password: "changeme"
```

When using calico >= 3.18 you can replace MetalLB speaker by calico Service LoadBalancer IP advertisement.
See [calico service IPs advertisement documentation](https://docs.projectcalico.org/archive/v3.18/networking/advertise-service-ips#advertise-service-load-balancer-ip-addresses).
In this scenario you should disable the MetalLB speaker and configure the `calico_advertise_service_loadbalancer_ips` to match your `ip_range`

```yaml
metallb_speaker_enabled: false
metallb_config:
  address_pools:
    primary:
      ip_range:
        - 10.5.0.0/16
      auto_assign: true
  layer2:
    - primary
calico_advertise_service_loadbalancer_ips: "{{ metallb_config.address_pools.primary.ip_range }}"
```

If you have additional loadbalancer IP pool in `metallb_config.address_pools` , ensure to add them to the list.

```yaml
metallb_speaker_enabled: false
metallb_config:
  address_pools:
    primary:
      ip_range:
        - 10.5.0.0/16
      auto_assign: true
    pool1:
      ip_range:
        - 10.6.0.0/16
      auto_assign: true
    pool2:
      ip_range:
        - 10.10.0.0/16
      auto_assign: true
  layer2:
    - primary
  layer3:
    defaults:
      peer_port: 179
      hold_time: 120s
    communities:
      vpn-only: "1234:1"
      NO_ADVERTISE: "65535:65282"
    metallb_peers:
      peer1:
        peer_address: 10.6.0.1
        peer_asn: 64512
        my_asn: 4200000000
        communities:
          - vpn-only
        address_pool:
          - pool1
      peer2:
        peer_address: 10.10.0.1
        peer_asn: 64513
        my_asn: 4200000000
        communities:
          - NO_ADVERTISE
        address_pool:
          - pool2
calico_advertise_service_loadbalancer_ips:
  - 10.5.0.0/16
  - 10.6.0.0/16
  - 10.10.0.0/16
```

## Upgrading from MetalLB 0.13.x

### Check speaker nodes before upgrading

Since [MetalLB 0.14.2](https://metallb.io/release-notes/#version-0142), speakers skip nodes with the `node.kubernetes.io/exclude-from-external-load-balancers` label for both Layer 2 and BGP announcements.
On [single-node and control-plane-only clusters](https://metallb.io/troubleshooting/#metallb-is-not-advertising-my-service-from-my-control-plane-nodes-or-from-my-single-node-cluster), this can exclude every speaker.
A `LoadBalancer` Service can keep its external IP but become unreachable even when the speaker Pods are running.

Set `namespace` to your inventory's `metallb_namespace` value. If you use MetalLB speakers, compare the excluded nodes with the nodes running speakers.

```bash
namespace=metallb-system
kubectl get nodes -l node.kubernetes.io/exclude-from-external-load-balancers
kubectl -n "$namespace" get pods -l app=metallb,component=speaker -o wide
```

Make sure each Service has at least one eligible speaker on a node without the label.
You can remove the label from a node intended to receive external traffic.
Replace `node1` with the chosen node. This change also affects other external load balancers that honor the label.

```bash
kubectl label node node1 node.kubernetes.io/exclude-from-external-load-balancers-
```

### Migrate legacy address pools before upgrading

MetalLB 0.14.2 dropped support for `AddressPool`. Kubespray stops before applying the new manifest if any legacy pools exist.
Check whether the old CRD exists.

```bash
kubectl get crd addresspools.metallb.io --ignore-not-found
```

If the CRD exists, list its objects across all namespaces.

```bash
kubectl get addresspools.metallb.io --all-namespaces -o yaml
```

Back up any legacy pools and migrate their address ranges and announcement settings to `IPAddressPool` and the corresponding `L2Advertisement` or `BGPAdvertisement`.
Remove the migrated `AddressPool` objects before rerunning Kubespray. Existing `IPAddressPool`, `BGPPeer` and advertisement resources are preserved.

### Update metrics scraping

MetalLB now serves authenticated metrics over HTTPS. Kubespray keeps the default `metallb_port` of `7472`.
For annotation-based scraping, configure the scraper to use `prometheus.io/scheme: https`, a bearer token and TLS verification.

### Clean up legacy resources manually after upgrading

Kubespray leaves the old CRD, webhook Service and Secret in place. Use your `metallb_namespace` value for `$namespace` below.
Before cleanup, verify that the controller has rolled out, the new webhook resources exist and clients can still reach your `LoadBalancer` Services from outside the cluster.

```bash
kubectl -n "$namespace" rollout status deployment/controller
kubectl -n "$namespace" get service/metallb-webhook-service secret/metallb-webhook-cert
```

**Deleting a CRD deletes all its objects in every namespace.**
If the legacy CRD exists, check again for `AddressPool` objects. Only delete the CRD if the check succeeds and returns no objects.

```bash
if pools=$(kubectl get addresspools.metallb.io --all-namespaces -o name) && [ -z "$pools" ]; then
  kubectl delete crd addresspools.metallb.io
fi
```

In a shared namespace, other applications may use the same webhook resource names.
Delete each resource only after confirming it belongs to the old MetalLB installation and is no longer in use.

```bash
kubectl -n "$namespace" delete service/webhook-service
kubectl -n "$namespace" delete secret/webhook-server-cert
```
