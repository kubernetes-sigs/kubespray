# kube-vip

kube-vip provides Kubernetes clusters with a virtual IP and load balancer for both the control plane (for building a highly-available cluster) and Kubernetes Services of type LoadBalancer without relying on any external hardware or software.

## Prerequisites

You have to configure `kube_proxy_strict_arp` when the kube_proxy_mode is `ipvs` and kube-vip ARP is enabled.

```yaml
kube_proxy_strict_arp: true
```

## Install

You have to explicitly enable the kube-vip extension:

```yaml
kube_vip_enabled: true
```

You also need to enable
[kube-vip as HA, Load Balancer, or both](https://kube-vip.io/docs/installation/static/#kube-vip-as-ha-load-balancer-or-both):

```yaml
# HA for control-plane, requires a VIP
kube_vip_controlplane_enabled: true
kube_vip_address: 10.42.42.42
kube_apiserver_endpoint: "https://{{ kube_vip_address }}:6443"
kube_apiserver_cluster_internal_endpoint: "https://{{ kube_vip_address }}:6443"
# kube_vip_interface: ens160

# LoadBalancer for services
kube_vip_services_enabled: false
# kube_vip_services_interface: ens320
```

> Note: When using `kube-vip` as LoadBalancer for services,
[additional manual steps](https://kube-vip.io/docs/usage/cloud-provider/)
are needed.

If using [local traffic policy](https://kube-vip.io/docs/usage/kubernetes-services/#external-traffic-policy-kube-vip-v050):

```yaml
kube_vip_enableServicesElection: true
```

If using [ARP mode](https://kube-vip.io/docs/installation/static/#arp) :

```yaml
kube_vip_arp_enabled: true
```

If using [BGP mode](https://kube-vip.io/docs/installation/static/#bgp) :

```yaml
kube_vip_bgp_enabled: true
kube_vip_local_as: 65000
kube_vip_bgp_routerid: 192.168.0.2
kube_vip_bgppeers:
- 192.168.0.10:65000::false
- 192.168.0.11:65000::false
# kube_vip_bgp_peeraddress:
# kube_vip_bgp_peerpass:
# kube_vip_bgp_peeras:
# kube_vip_bgp_sourceip:
# kube_vip_bgp_sourceif:
```

Without leader election every control-plane node announces the VIP over BGP, so an upstream router using ECMP keeps
sending traffic to a node whose kube-apiserver is down. kube-vip >= v1.2.0 can poll an HTTP endpoint and
[withdraw the BGP route while the control plane is unhealthy](https://kube-vip.io/docs/usage/bgp-health-check/).

Set `kube_vip_control_plane_health_check_address` to enable the check. Use kube-vip v1.2.4 or later
when possible. The minimum supported release is v1.2.0, including when overriding `kube_vip_image_tag`.
The polling period and timeout must be positive integers in seconds.

If a local proxy listens on localhost, use the node’s own API server address covered by its certificate.
A proxy can forward checks to healthy peers and hide a local failure.

```yaml
# If your current version is older than v1.2.0, set kube_vip_version to 1.2.4 or newer.
kube_vip_control_plane_health_check_address: https://localhost:6443/livez
# kube_vip_control_plane_health_check_period_seconds: 5
# kube_vip_control_plane_health_check_timeout_seconds: 3
# kube_vip_control_plane_health_check_failure_threshold: 3
kube_vip_control_plane_health_check_ca_path: /etc/kubernetes/pki/ca.crt
```

`kube_vip_control_plane_health_check_ca_path` is only needed when the endpoint uses a certificate the health check
client cannot verify with the system trust store, such as the cluster's own CA. The file must exist at that path on
every node running kube-vip, since it is mounted read-only into the kube-vip pod. With the default layout the cluster
CA is at `/etc/kubernetes/ssl/ca.crt` and is also reachable via the `/etc/kubernetes/pki` compatibility symlink.

If using [control plane load-balancing](https://kube-vip.io/docs/about/architecture/#control-plane-load-balancing):

```yaml
kube_vip_lb_enable: true
```

In addition, [load-balancing method](https://kube-vip.io/docs/installation/flags/#environment-variables) could be changed:

```yaml
kube_vip_lb_fwdmethod: masquerade
```

If you want to adjust the parameters of [kube-vip LeaderElection](https://kube-vip.io/docs/installation/flags/#environment-variables):

```yaml
kube_vip_leaseduration: 30
kube_vip_renewdeadline: 20
kube_vip_retryperiod: 4
```

To expose [Prometheus metrics](https://kube-vip.io/docs/installation/flags/#environment-variables) from the kube-vip static pod, set `kube_vip_metrics_enabled`. `kube_vip_metrics_port` is an integer; the manifest sets `prometheus_server` to `:PORT` because kube-vip passes that value to Go's HTTP listen address (see [`servePrometheusHTTPServer` in kube-vip](https://github.com/kube-vip/kube-vip/blob/main/cmd/kube-vip.go)). The manifest `ports` entry uses the same number for tooling that reads the pod spec.

Kubespray defaults `kube_vip_metrics_port` to `2112`, matching upstream kube-vip's `--prometheusHTTPServer` default. Override it if your scrape config expects another port.

```yaml
kube_vip_metrics_enabled: true
# kube_vip_metrics_port: 2112
```
