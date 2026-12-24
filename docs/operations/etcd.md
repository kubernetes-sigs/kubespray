# etcd

## Deployment Types

It is possible to deploy etcd with three methods. To change the default deployment method (host), use the `etcd_deployment_type` variable. Possible values are `host`, `kubeadm`, and `docker`.

### Host

Host deployment is the default method. Using this method will result in etcd installed as a systemd service.

### Docker

Installs docker in etcd group members and runs etcd on docker containers. Only usable when `container_manager` is set to `docker`.

### Kubeadm

This deployment method is experimental and is only available for new deployments. This deploys etcd as a static pod on control plane hosts.

## Metrics

To expose metrics on a separate HTTP port, define it in the inventory with:

```yaml
etcd_metrics_port: 2381
```

To create a service `etcd-metrics` and associated endpoints in the `kube-system` namespace,
define its labels in the inventory with:

```yaml
etcd_metrics_service_labels:
  k8s-app: etcd
  app.kubernetes.io/managed-by: Kubespray
  app: kube-prometheus-stack-kube-etcd
  release: kube-prometheus-stack
```

The last two labels in the above example allows to scrape the metrics from the
[kube-prometheus-stack](https://github.com/prometheus-community/helm-charts/tree/main/charts/kube-prometheus-stack)
chart when it is installed with the release name `kube-prometheus-stack` and the following Helm `values.yaml`:

```yaml
kubeEtcd:
  service:
    enabled: false
```

If your Helm release name is different, adjust the `release` label accordingly.

To fully override metrics exposition URLs, define it in the inventory with:

```yaml
etcd_listen_metrics_urls: "http://0.0.0.0:2381"
```

If you choose to expose metrics on specific node IPs (for example `10.141.4.22`, `10.141.4.23`, `10.141.4.24`) in `etcd_listen_metrics_urls`,
you can configure kube-prometheus-stack to scrape those endpoints directly with:

```yaml
kubeEtcd:
  enabled: true
  endpoints:
    - 10.141.4.22
    - 10.141.4.23
    - 10.141.4.24
```

## I/O scheduling for host etcd

Set the following inventory variables to configure the systemd I/O scheduling
class and priority for host etcd and, if enabled, its events cluster.

```yaml
etcd_io_scheduling_class: best-effort
etcd_io_scheduling_priority: 0
```

The class can be `realtime`, `best-effort`, or `idle`. For `realtime` and
`best-effort`, the priority ranges from 0 (highest) to 7 (lowest). Each
option defaults to unset and leaves its systemd default in place. These
options apply when `etcd_deployment_type` is `host`.

## Extra systemd settings for host etcd

Use `etcd_host_service_extra_vars` to add settings to the `[Service]` section of
the systemd unit of host etcd and, if enabled, its events cluster:

```yaml
etcd_host_service_extra_vars:
  TimeoutStartSec: 15min
  OOMScoreAdjust: -999
```

A longer `TimeoutStartSec` helps a member with a large database, which can need
more than systemd's default of 90 seconds to load it. If a member may still be
starting when the playbook runs, also raise `etcd_retries` so that the health
check waits long enough.

The settings come first in the section, so they cannot replace single-value
settings that kubespray writes itself, such as `Type` or `Restart`. Settings that
systemd accepts more than once add up instead. Do not set `ExecStart`: a second
one makes the unit invalid. Changing the settings restarts etcd. They apply when
`etcd_deployment_type` is `host`.
