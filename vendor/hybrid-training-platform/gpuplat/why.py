"""Why is this job waiting, and who can do something about it?

Follows docs/runbooks/quota-starvation.md. Message texts are those of Kueue v0.20. The first question is always the same: did Kueue let the job in?
  no   it waits for the team's quota, or asks for something its queue will never give it
  yes  quota is reserved, but no machine can run it: more quota won't help

    python -m gpuplat.why --kubeconfig .local/kubeconfig.yaml -n team-a my-job
    python -m gpuplat.why --kubeconfig .local/kubeconfig.yaml -n team-a --all
"""
import argparse
import json
import re
import subprocess
import sys

QUEUE = "kueue.x-k8s.io/queue-name"
BROKEN = ("ImagePullBackOff", "ErrImagePull", "InvalidImageName", "CreateContainerConfigError", "CreateContainerError", "CrashLoopBackOff")


def _condition(obj, kind):
    return next((c for c in (obj or {}).get("status", {}).get("conditions") or [] if c.get("type") == kind), None)


def _true(obj, kind):
    return (_condition(obj, kind) or {}).get("status") == "True"


def quota(cluster_queue):
    """"nvidia.com/gpu in t4: 2 of 2 used" for each resource and GPU type in the queue. Borrowed quota can make it more than it owns."""
    used = {(f["name"], r["name"]): r.get("total", "0") for f in cluster_queue.get("status", {}).get("flavorsUsage") or []
            for r in f.get("resources", [])}
    return [f"{r['name']} in {f['name']}: {used.get((f['name'], r['name']), '0')} of {r['nominalQuota']} used"
            for g in cluster_queue["spec"].get("resourceGroups", []) for f in g["flavors"] for r in f["resources"]]


def flavors(message):
    """Kueue's reasons per GPU type ("flavor"): {name: {"quota", "capacity", "type", "taint"}}, and the resource over its maximum."""
    found, resource = {}, None
    for kind, pattern in (("quota", r"insufficient unused quota for (\S+) in flavor ([^\s,]+)"),
                          ("capacity", r"insufficient quota for (\S+) in flavor ([^\s,]+),[^>]*> maximum capacity"),
                          ("type", r"()flavor ([^\s,]+) doesn't match node affinity"),
                          ("taint", r"untolerated taint ()\{[^}]*\} in flavor ([^\s,]+)")):
        for m in re.finditer(pattern, message):
            found.setdefault(m[2], set()).add(kind)
            resource = m[1] if kind == "capacity" else resource
    return found, resource


def explain(job, workload, pods, local_queue, cluster_queue):
    """Pure. Objects as kubectl returns them, None when they don't exist.
    `waiting_helps`: yes, no, or maybe (time alone can fix it, depending on what a person finds)."""
    def answer(state, reason, step, owner, waiting_helps):
        return {"job": job["metadata"]["name"], "state": state, "reason": reason, "next_step": step, "owner": owner,
                "waiting_helps": waiting_helps, "quota": quota(cluster_queue) if cluster_queue else []}

    if _true(job, "Complete") or _true(job, "Failed"):
        return answer("finished", "the job has ended", "Nothing is waiting", "-", "no")

    queue = job["metadata"].get("labels", {}).get(QUEUE)
    if not queue:
        if job.get("spec", {}).get("suspend"):
            return answer("no queue", f"the job is suspended and has no {QUEUE} label", "Add the label with the team's queue",
                          "job owner", "no")
        r = placement(answer, pods)       # Kueue ignores it, so only the machines matter
        return r | {"reason": r["reason"] + f". It has no {QUEUE} label, so it runs outside the team's quota"}
    if local_queue is None:
        return answer("no queue", f"queue '{queue}' doesn't exist in this namespace", "Use an existing queue name", "job owner", "no")

    finished = _condition(workload, "Finished")
    if finished and finished["status"] == "True":
        return answer("will never start", finished.get("message", ""), "Fix the cause, then create the job again", "job owner", "no")
    if _true(workload, "Admitted"):
        if _true(workload, "Evicted"):
            return answer("being stopped", _condition(workload, "Evicted").get("message", ""),
                          "Nothing: it goes back to the queue by itself", "-", "yes")
        return placement(answer, pods)

    active = _condition(cluster_queue, "Active")
    if cluster_queue is None or (active and active["status"] != "True"):
        why = active.get("message", "") if active else "its ClusterQueue doesn't exist"
        return answer("queue stopped", why, "Fix or restart the ClusterQueue", "platform team", "no")
    if workload is None:
        return answer("not seen yet", "Kueue hasn't created a Workload for the job",
                      "Check again in a minute, then check that Kueue is running", "platform team", "maybe")
    if workload["spec"].get("active") is False:
        return answer("switched off", "the Workload is deactivated", "Reactivate it, or delete the job", "job owner", "no")
    if _true(workload, "QuotaReserved"):
        checks = [c["name"] + (f" ({c['message']})" if c.get("message") else "")
                  for c in workload["status"].get("admissionChecks") or [] if c.get("state") != "Ready"]
        return answer("waiting for a check", "it has quota, but these checks haven't passed: " + (", ".join(checks) or "unknown"),
                      "Look at the named admission check", "platform team", "maybe")

    condition = _condition(workload, "QuotaReserved") or {}
    message, reason = condition.get("message", ""), condition.get("reason", "")
    if reason in ("Suspended", "Misconfigured") or "is stopped" in message or "doesn't match ClusterQueue selector" in message:
        return answer("queue stopped", message, "Restart the queue, or correct its settings", "platform team", "no")
    if "Pending the preemption" in message or message.startswith("Preempted"):
        return answer("making room", message, "Nothing: lent GPUs are being taken back, or it was moved back in line", "-", "yes")
    by_flavor, resource = flavors(message)
    if any(kinds == {"quota"} for kinds in by_flavor.values()):      # waiting works for at least one GPU type
        return answer("waiting for quota", message, "Wait, stop another of the team's jobs, or ask for a quota review",
                      "team lead", "yes")
    kinds = set().union(*by_flavor.values())
    if "taint" in kinds:
        return answer("GPU pool out of use", message, "Restore the pool that was marked unavailable (docs/runbooks/gpu-node-lost.md)",
                      "platform team", "no")
    if "capacity" in kinds:
        return answer("can never fit", message, f"Ask for less {resource}, or for a bigger quota", "job owner", "no")
    if "type" in kinds:
        return answer("wrong GPU type", message, "Change or remove the job's node selector", "job owner", "no")
    if "unavailable in ClusterQueue" in message:
        return answer("not covered by the queue", message, "Remove that request, or have the resource added to the queue",
                      "job owner", "no")
    return answer("waiting, reason unknown", message or "Kueue gave no reason", "Read `kubectl describe workload`",
                  "platform team", "maybe")


def placement(answer, pods):
    """The queue isn't the problem. Are the machines, or the job itself?"""
    live = [p for p in pods if not p["metadata"].get("deletionTimestamp") and p["status"].get("phase") not in ("Succeeded", "Failed")]
    for p in live:
        c = _condition(p, "PodScheduled")
        if c and c["status"] == "False" and c.get("reason") == "Unschedulable":
            message = c.get("message", "")
            if "affinity/selector" in message and not re.search("Insufficient|unschedulable|taint", message):
                return answer("no such machine", message, "No node has the labels the job asks for: correct its node selector",
                              "job owner", "no")
            return answer("no machine can run it", message,
                          "Check for cordoned or lost GPU nodes (docs/runbooks/gpu-node-lost.md). If all are healthy, wait for "
                          "GPUs on one node to free up. More quota won't help", "platform team",
                          "maybe" if "Insufficient" in message else "no")
    for p in live:
        for c in p["status"].get("containerStatuses") or []:
            w = c.get("state", {}).get("waiting") or {}
            if w.get("reason") in BROKEN:
                return answer("container can't start", f"{w['reason']}: {w.get('message', '')}", "Fix the image or the job's settings",
                              "job owner", "no")
    if live and all(p["status"].get("phase") == "Running" for p in live):
        return answer("running", "all its pods are running", "Nothing is waiting", "-", "no")
    return answer("starting", "its pods are being created, or are pulling images",
                  "If this lasts, read `kubectl describe pod`", "job owner", "yes")


def main(argv=None):
    p = argparse.ArgumentParser(description="Why is this job waiting?")
    p.add_argument("job", nargs="?")
    p.add_argument("--all", action="store_true", help="every unfinished job in the namespace")
    p.add_argument("-n", "--namespace", required=True)
    p.add_argument("--kubeconfig", required=True)
    a = p.parse_args(argv)
    if bool(a.job) == a.all:
        p.error("name one job, or use --all")

    def get(kind, *args):
        r = subprocess.run(["kubectl", "--kubeconfig", a.kubeconfig, "get", kind, *args, "-o", "json"],
                           capture_output=True, text=True)
        if r.returncode:
            print(f"can't read {kind}: {r.stderr.strip()}", file=sys.stderr)
            raise SystemExit(2)
        return json.loads(r.stdout)["items"]

    ns = ("-n", a.namespace)
    jobs, workloads, pods = get("jobs", *ns), get("workloads.kueue.x-k8s.io", *ns), get("pods", *ns)
    local = {q["metadata"]["name"]: q for q in get("localqueues.kueue.x-k8s.io", *ns)}
    cluster = {q["metadata"]["name"]: q for q in get("clusterqueues.kueue.x-k8s.io")}
    if a.job and a.job not in {j["metadata"]["name"] for j in jobs}:
        print(f"no job {a.job} in {a.namespace}", file=sys.stderr)
        return 2
    for job in jobs:
        name, uid = job["metadata"]["name"], job["metadata"]["uid"]
        if a.job and name != a.job:
            continue
        lq = local.get(job["metadata"].get("labels", {}).get(QUEUE))
        owned = lambda o: any(r.get("uid") == uid for r in o["metadata"].get("ownerReferences", []))
        r = explain(job, next(filter(owned, workloads), None), list(filter(owned, pods)), lq,
                    cluster.get(lq["spec"]["clusterQueue"]) if lq else None)
        if a.all and r["state"] == "finished":
            continue
        print(f"{r['job']}: {r['state'].upper()}\n  why:   {r['reason']}\n  next:  {r['next_step']}  ({r['owner']})\n"
              f"  will waiting help: {r['waiting_helps']}" + "".join(f"\n  quota: {q}" for q in r["quota"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
