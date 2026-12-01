"""PromQL templates. Requires Prometheus and kube-state-metrics/cAdvisor labels."""
CLUSTER_CPU_CORES = 'sum(rate(container_cpu_usage_seconds_total{container!="",image!=""}[5m]))'
CLUSTER_MEMORY_BYTES = 'sum(container_memory_working_set_bytes{container!="",image!=""})'
PODS_RUNNING = 'sum(kube_pod_status_phase{phase="Running"})'
PODS_PENDING = 'sum(kube_pod_status_phase{phase="Pending"})'
NODES_READY = 'sum(kube_node_status_condition{condition="Ready",status="true"})'
NODES_TOTAL = 'count(kube_node_info)'
WORKLOAD_CPU = 'sum by (namespace,pod) (rate(container_cpu_usage_seconds_total{container!="",image!=""}[5m]))'
WORKLOAD_MEMORY = 'sum by (namespace,pod) (container_memory_working_set_bytes{container!="",image!=""})'
WORKLOAD_CPU_P95 = 'quantile_over_time(0.95, (sum by (namespace,pod) (rate(container_cpu_usage_seconds_total{container!="",image!=""}[5m])))[24h:5m])'
WORKLOAD_MEMORY_P95 = 'quantile_over_time(0.95, (sum by (namespace,pod) (container_memory_working_set_bytes{container!="",image!=""}))[24h:5m])'

WORKLOAD_METRIC_AGE = 'max by (namespace,pod) (time() - timestamp(container_memory_working_set_bytes{container!="",image!=""}))'
