"""Cluster state: only GET requests to Kubernetes and Prometheus."""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path

import httpx

from .registry import ToolError
from .torrents import age, ago, ago_seconds

SA = "/var/run/secrets/kubernetes.io/serviceaccount"  # where Kubernetes puts the account of this pod

# app name -> (namespace, start of the pod names, may its logs be read). Ruilingen: status only, its logs hold other people's data.
APPS = {
    "jellyfin": ("media", "jellyfin-", True),
    "sonarr": ("media", "sonarr-", True),
    "radarr": ("media", "radarr-", True),
    "lidarr": ("media", "lidarr-", True),
    "prowlarr": ("media", "prowlarr-", True),
    "bazarr": ("media", "bazarr-", True),
    "seerr": ("media", "seerr-", True),
    "qbittorrent": ("media", "qbittorrent-", True),
    "navidrome": ("media", "navidrome-", True),
    "homepage": ("homepage", "homepage-", True),
    "searxng": ("searxng", "searxng-", True),
    "grafana": ("monitoring", "grafana-", True),
    "nextcloud": ("nextcloud", "nextcloud-", True),
    "minecraft": ("minecraft", "minecraft-", True),
    "woodshed": ("woodshed", "", True),
    "dewdrop": ("dewdrop", "", True),
    "weatherstation": ("weatherstation", "", True),
    "open-webui": ("open-webui", "", True),
    "scopeo": ("scopeo", "", True),
    "ruilingen": ("ruilingen", "", False),
}
NOT_THE_APP = ("jellyfin-exporter-",)
BAD = (
    "error",
    "fail",
    "fatal",
    "exception",
    "panic",
    "denied",
    "refused",
    "timeout",
    "timed out",
    "killed",
    "corrupt",
    "no space",
)


class Kube:
    """The Kubernetes API, with the account of this pod. That account can only read, and not everything."""

    def __init__(
        self, url: str, token_file: str = "", ca: str | bool = True, transport: httpx.BaseTransport | None = None
    ) -> None:
        self.token_file = token_file
        self.http = httpx.Client(base_url=url, verify=ca, timeout=15, transport=transport)

    def head(self) -> dict:
        """The token is read again each time, because Kubernetes replaces it now and then."""
        return {"Authorization": "Bearer " + Path(self.token_file).read_text().strip()} if self.token_file else {}

    def _get(self, path: str, **params: object) -> httpx.Response:
        try:
            res = self.http.get(path, params=params, headers=self.head())
        except httpx.HTTPError as e:
            raise ToolError("the cluster did not answer") from e
        if res.status_code != 200:
            raise ToolError(f"the cluster refused this ({res.status_code})")
        return res

    def items(self, path: str, **params: object) -> list[dict]:
        """A list of things, such as all pods in a namespace."""
        return self._get(path, **params).json().get("items", [])

    def log(self, namespace: str, pod: str, container: str, lines: int, previous: bool = False) -> str:
        return self._get(
            f"/api/v1/namespaces/{namespace}/pods/{pod}/log",
            container=container,
            tailLines=lines,
            previous=str(previous).lower(),
            timestamps="true",
        ).text


def split_log(line: str, now: float) -> tuple[float | None, str]:
    """(how many seconds ago, the text) of a log line that starts with Kubernetes' own time."""
    stamp, _, text = line.partition(" ")
    try:
        return ago_seconds(stamp[:19] + "Z", now), text
    except ValueError:
        return None, line


class Prometheus:
    """The measurements of the cluster."""

    def __init__(self, url: str, transport: httpx.BaseTransport | None = None) -> None:
        self.http = httpx.Client(base_url=url, timeout=15, transport=transport)

    def query(self, q: str) -> list[tuple[dict, float]]:
        """The answer to a question in Prometheus' own language: [(labels, value)]."""
        try:
            res = self.http.get("/api/v1/query", params={"query": q})
            res.raise_for_status()
            return [(r["metric"], float(r["value"][1])) for r in res.json()["data"]["result"]]
        except (httpx.HTTPError, ValueError, KeyError) as e:
            raise ToolError("the measurements (Prometheus) did not answer") from e


def problems(pod: dict) -> str:
    """Why this pod is not fine; "" when it is."""
    status = pod.get("status", {})
    if (
        status.get("phase") == "Succeeded"
        or any(o.get("kind") == "Job" for o in pod["metadata"].get("ownerReferences", []))
        and status.get("phase") != "Failed"
    ):
        return ""
    if status.get("phase") == "Failed":
        return f"failed {status.get('reason', '')}".strip()
    out = []
    for c in status.get("initContainerStatuses", []) + status.get("containerStatuses", []):
        waiting = c.get("state", {}).get("waiting")
        last = c.get("lastState", {}).get("terminated")
        ended = c.get("state", {}).get("terminated")
        if waiting and waiting.get("reason") not in ("PodInitializing", "ContainerCreating"):
            out.append(f"{c['name']}: {waiting.get('reason')} {waiting.get('message', '')[:200]}".strip())
        elif waiting:
            out.append(f"{c['name']}: starting")
        elif not c.get("ready") and not (ended and ended.get("exitCode") == 0):
            out.append(f"{c['name']}: running but not ready")
        if last and out:
            out.append(f"{c['name']} last stopped: {last.get('reason')}, exit code {last.get('exitCode')}")
    if not out and status.get("phase") == "Pending":
        why = next((c.get("message", "") for c in status.get("conditions", []) if c.get("status") == "False"), "")
        out.append(f"cannot start: {why[:250]}")
    return "; ".join(out)


class Cluster:
    """The tools about servers and apps. Each returns short plain text for the model."""

    def __init__(self, kube: Kube, prom: Prometheus, now: Callable[[], float] = time.time) -> None:
        self.kube, self.prom, self.now = kube, prom, now

    def _pods(self, app: str) -> list[dict]:
        """The running copies of an app, without the pods of jobs."""
        namespace, start, _ = APPS[app]
        return [
            p
            for p in self.kube.items(f"/api/v1/namespaces/{namespace}/pods")
            if p["metadata"]["name"].startswith(start)
            and not p["metadata"]["name"].startswith(NOT_THE_APP)
            and not any(o.get("kind") == "Job" for o in p["metadata"].get("ownerReferences", []))
        ]

    def cluster_status(self) -> str:
        """Servers, apps with a problem, alerts, and how busy each server is."""
        nodes = self.kube.items("/api/v1/nodes")
        ready = [n for n in nodes if any(c["type"] == "Ready" and c["status"] == "True" for c in n["status"]["conditions"])]
        out = [f"servers ready: {len(ready)} of {len(nodes)}"]
        for n in nodes:
            wrong = [c["type"] for c in n["status"]["conditions"] if c["type"] != "Ready" and c["status"] == "True"]
            if n not in ready or wrong or n["spec"].get("unschedulable"):
                out.append(
                    f"  {n['metadata']['name']}: {', '.join(wrong) or ('not ready' if n not in ready else 'closed for new apps')}"
                )
        bad = [(p["metadata"], why) for p in self.kube.items("/api/v1/pods") if (why := problems(p))]
        out.append(f"apps with a problem: {len(bad)}")
        out += [f"  {m['namespace']}/{m['name']}: {why[:300]}" for m, why in bad[:12]]
        try:
            alerts = [m for m, _ in self.prom.query('ALERTS{alertstate="firing",alertname!="Watchdog"}')]
            out.append(f"alerts: {len(alerts)}")
            out += [
                "  "
                + ", ".join([m["alertname"]] + [m[k] for k in ("namespace", "persistentvolumeclaim", "pod", "node") if k in m])
                for m in alerts[:12]
            ]
            load = self.prom.query('1 - avg by (node) (rate(node_cpu_seconds_total{mode="idle"}[5m]))')
            memory = {
                m.get("node"): v for m, v in self.prom.query("1 - node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes")
            }
            heat = {m.get("node"): v for m, v in self.prom.query("max by (node) (node_hwmon_temp_celsius)")}
            for m, v in sorted(load, key=lambda x: str(x[0].get("node"))):
                node = m.get("node")
                hot = f", {heat[node]:.0f} C" if node in heat else ""
                out.append(f"  {node}: processor {v:.0%}, memory {memory.get(node, 0):.0%}{hot}")
        except ToolError as e:
            out.append(str(e))
        return "\n".join(out)

    def why_is_down(self, app: str) -> str:
        """Everything that can explain why an app is broken: its state, the warnings and its logs."""
        namespace, _, may_read_logs = APPS[app]
        pods = self._pods(app)
        if not pods:
            return f"{app} has no running copies: it is stopped (scaled to 0) or was removed"
        out = [line for pod in pods[:4] for line in self._pod_state(pod)]
        names = sorted(pod["metadata"]["name"] for pod in pods[:4])
        out += self._warnings(namespace, names)
        if not may_read_logs:
            return "\n".join([*out, "its logs are closed to the assistant"])
        out.append(f"command to restart it: kubectl -n {namespace} delete pod {' '.join(names)}")
        for pod in pods[:2]:
            for container in pod["status"].get("containerStatuses", []):
                out += self._log_summary(namespace, pod["metadata"]["name"], container)
        return "\n".join(out)

    def _pod_state(self, pod: dict) -> list[str]:
        """Where a pod runs, what is wrong with it, how often it restarted and why it stopped the last time."""
        containers = pod["status"].get("containerStatuses", [])
        why = problems(pod)
        out = [
            f"{pod['metadata']['name']} on {pod['spec'].get('nodeName', 'no server yet')}: {why or 'running and ready'}; "
            f"{sum(c.get('restartCount', 0) for c in containers)} restarts; "
            f"started {ago(pod['status'].get('startTime'), self.now())}"
        ]
        for container in containers:
            last = container.get("lastState", {}).get("terminated")
            if last and not why:  # with a problem, problems() has said this already
                out.append(
                    f"  {container['name']} last stopped {ago(last.get('finishedAt'), self.now())}: {last.get('reason')}, "
                    f"exit code {last.get('exitCode')}"
                )
        return out

    def _warnings(self, namespace: str, pods: list[str]) -> list[str]:
        """The last five warnings that Kubernetes gave about these pods."""

        def when(event: dict) -> str:
            return event.get("lastTimestamp") or event.get("eventTime") or ""

        events = [
            event
            for event in self.kube.items(f"/api/v1/namespaces/{namespace}/events")
            if event.get("type") == "Warning" and event.get("involvedObject", {}).get("name") in pods
        ]
        events.sort(key=when)
        lines = [f"  {ago(when(e), self.now())}: {e.get('reason')}: {e.get('message', '')[:250]}" for e in events[-5:]]
        return ["warnings: " + ("" if events else "none"), *lines]

    def _log_summary(self, namespace: str, pod: str, container: dict) -> list[str]:
        """What stands out in the log of one container. After a crash we read the log of the run that crashed."""
        crashed = "waiting" in container.get("state", {}) and container.get("restartCount", 0) > 0
        try:
            log = self.kube.log(namespace, pod, container["name"], 300, crashed)
        except ToolError:
            return []
        lines = [split_log(line, self.now()) for line in log.splitlines()]
        wrong = [(seconds, text) for seconds, text in lines if any(word in text.lower() for word in BAD)]
        # an error of yesterday is not what is wrong now
        recent = [(seconds, text) for seconds, text in wrong if seconds is None or seconds < 3600]
        if recent:
            said = f"{len(recent)} lines of the last hour look like a problem"
        elif wrong:
            said = (
                f"no problem in the last hour; the newest older one is from {age(wrong[-1][0] or 0)} ago, so probably solved"
            )
        else:
            said = f"no problem in the last {len(lines)} lines"
        show = recent[-8:] or (lines[-5:] if crashed else wrong[-2:])
        return [
            f"log of {container['name']}: {said}",
            *(f"  {age(seconds) + ' ago: ' if seconds is not None else ''}{text[:250]}" for seconds, text in show),
        ]

    def app_commands(self, app: str) -> str:
        """Exact commands for the owner's terminal, made here from what runs now, so the model does not have to guess names."""
        namespace, _, _ = APPS[app]
        pods = self._pods(app)
        if not pods:
            return f"{app} has no running copies\nsee what is there:\nkubectl -n {namespace} get all"
        out = []
        for p in pods[:3]:
            name, labels, many = p["metadata"]["name"], p["metadata"].get("labels", {}), len(p["spec"]["containers"]) > 1
            key = next((k for k in ("app.kubernetes.io/instance", "app.kubernetes.io/name", "app") if k in labels), "")
            which = f" -l {key}={labels[key]}" if key else ""
            first = p["spec"]["containers"][0]["name"]
            out += [
                f"watch it:\nkubectl -n {namespace} get pods{which} -w",
                f"all details:\nkubectl -n {namespace} describe pod {name}",
                f"follow its log:\nkubectl -n {namespace} logs -f {name}{' -c ' + first if many else ''}",
            ]
            if app != "ruilingen":  # other people use it
                out += [
                    f"a shell inside it:\nkubectl -n {namespace} exec -it {name}{' -c ' + first if many else ''} -- sh",
                    f"restart it:\nkubectl -n {namespace} delete pod {name}",
                ]
        return "\n".join(dict.fromkeys(out))

    def app_logs(self, app: str, lines: int = 40, words: str = "") -> str:
        """The last lines of the log, or the last lines that have all these words."""
        namespace, _, allowed = APPS[app]
        if not allowed:
            raise ToolError("the logs of this app are closed to the assistant")
        out = []
        for p in self._pods(app)[:2]:
            for c in p["spec"]["containers"]:
                text = self.kube.log(namespace, p["metadata"]["name"], c["name"], 2000 if words else lines).splitlines()
                part = [split_log(x, self.now()) for x in text if all(w in x.lower() for w in words.lower().split())][-lines:]
                out += [f"{p['metadata']['name']}, {c['name']}, {len(part)} lines"]
                out += [f"{age(t) + ' ago: ' if t is not None else ''}{x[:300]}" for t, x in part]
        return "\n".join(out) or f"{app} has no running copies"

    def recent_changes(self, hours: int = 24) -> str:
        """What was really rolled out, from the cluster itself: every new version of an app leaves a ReplicaSet or revision."""
        out = []
        for path in ("/apis/apps/v1/replicasets", "/apis/apps/v1/controllerrevisions"):
            for r in self.kube.items(path):
                meta = r["metadata"]
                if ago_seconds(meta["creationTimestamp"], self.now()) > hours * 3600:
                    continue
                template = (r.get("spec") or r.get("data", {}).get("spec", {})).get("template", {}).get("spec", {})
                images = ", ".join(c.get("image", "?").split("@")[0].rsplit("/", 1)[-1] for c in template.get("containers", []))
                owner = next((o["name"] for o in meta.get("ownerReferences", [])), meta["name"])
                out.append((meta["creationTimestamp"], f"{meta['namespace']}/{owner} rolled out: {images}"))
        out.sort(reverse=True)
        head = []
        for k in self.kube.items("/apis/kustomize.toolkit.fluxcd.io/v1/kustomizations"):
            ok = next((c for c in k.get("status", {}).get("conditions", []) if c["type"] == "Ready"), {})
            head.append(
                f"Flux {k['metadata']['name']}: {'up to date' if ok.get('status') == 'True' else 'PROBLEM'}, "
                f"{ok.get('message', '')[:200]}"
            )
        return "\n".join(
            head + [f"rolled out in the last {hours} hours: {len(out)}"] + [f"  {ago(t, self.now())}: {x}" for t, x in out[:25]]
        )

    def storage_status(self) -> str:
        """How full everything is, the health of the disks, and volumes with a problem."""
        out = ["fullest app volumes:"]
        used = "kubelet_volume_stats_used_bytes / kubelet_volume_stats_capacity_bytes"
        for m, v in self.prom.query(f"topk(8, max by (namespace, persistentvolumeclaim) ({used}))"):
            out.append(f"  {m.get('namespace')}/{m.get('persistentvolumeclaim')}: {v:.0%} full")
        out.append("disks of the servers:")
        disks = self.prom.query('1 - node_filesystem_avail_bytes{mountpoint="/"} / node_filesystem_size_bytes{mountpoint="/"}')
        out += [f"  {m.get('node')}: {v:.0%} full" for m, v in sorted(disks, key=lambda x: -x[1])]
        sick = self.prom.query("min by (node, device) (smartctl_device_smart_status) == 0")
        out.append(
            "disk health: "
            + (", ".join(f"{m.get('node')} {m.get('device')} FAILS its own test" for m, _ in sick) or "no disk reports a problem")
        )
        volumes = self.kube.items("/apis/longhorn.io/v1beta2/namespaces/longhorn-system/volumes")
        bad = [v for v in volumes if v["status"].get("robustness") in ("degraded", "faulted")]
        out.append(f"Longhorn volumes: {len(volumes)}, with a problem: {len(bad)}")
        out += [
            f"  {v['status']['kubernetesStatus'].get('pvcName', v['metadata']['name'])}: {v['status']['robustness']}"
            for v in bad[:10]
        ]
        return "\n".join(out)

    def backup_status(self) -> str:
        """When each backup job last succeeded, and which volumes have an old backup or none."""
        out = ["backup jobs, last success:"]
        for j in self.kube.items("/apis/batch/v1/cronjobs"):
            name = j["metadata"]["name"]
            if "backup" in name or "dump" in name:
                out.append(
                    f"  {j['metadata']['namespace']}/{name}: {ago(j.get('status', {}).get('lastSuccessfulTime'), self.now())}"
                    + (" (switched off)" if j["spec"].get("suspend") else "")
                )
        old, none, fine = [], [], 0
        for v in self.kube.items("/apis/longhorn.io/v1beta2/namespaces/longhorn-system/volumes"):
            state = v["status"].get("kubernetesStatus", {})
            name, last = (
                f"{state.get('namespace', '')}/{state.get('pvcName') or v['metadata']['name']}",
                v["status"].get("lastBackupAt"),
            )
            if not last:
                none.append(name)
            elif ago_seconds(last, self.now()) > 36 * 3600:
                old.append(f"{name} ({ago(last, self.now())})")
            else:
                fine += 1
        out.append(
            f"volumes with a backup from the last 36 hours: {fine}; with an older one: {len(old)}; WITHOUT ANY BACKUP: {len(none)}"
        )
        out.append("older backup: " + (", ".join(sorted(old)[:15]) or "none"))
        out.append("without any backup (some on purpose): " + (", ".join(sorted(none)[:25]) or "none"))
        return "\n".join(out)

    def tunnel(self) -> float | None:
        """Bytes per second coming in through qBittorrent's VPN; None when it is not measured."""
        try:
            got = self.prom.query(
                'sum(rate(container_network_receive_bytes_total{namespace="media",pod=~"qbittorrent-.*",interface="tun0"}[5m]))'
            )
        except ToolError:
            return None
        return got[0][1] if got else None
