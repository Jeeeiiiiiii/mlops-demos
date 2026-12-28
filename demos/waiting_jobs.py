"""A GPU job that doesn't start: the raw message next to what the person needs to know."""
import streamlit as st

from demos.common import footer, intro, pair, side
from gpuplat.why import QUEUE, explain


def cond(kind, status="True", **more):
    return {"type": kind, "status": status, **more}


def queued(message):
    return {"spec": {}, "status": {"conditions": [cond("QuotaReserved", "False", message=message)]}}


JOB = {"metadata": {"name": "train-model", "labels": {QUEUE: "team-a"}}, "status": {}}
ADMITTED = {"spec": {}, "status": {"conditions": [cond("QuotaReserved"), cond("Admitted")]}}
NO_NODE = {"metadata": {}, "status": {"phase": "Pending", "conditions": [cond(
    "PodScheduled", "False", reason="Unschedulable", message="0/4 nodes are available: 3 Insufficient nvidia.com/gpu.")]}}
START = "couldn't assign flavors to pod set main: "
FULL = START + "insufficient unused quota for nvidia.com/gpu in flavor t4, 1 more needed"
SITUATIONS = {       # name: (the queue's record of the job, its pods, GPUs the team has in use)
    "The team's GPUs are all in use": (queued(FULL), [], 2),
    "There is quota, but no free machine": (ADMITTED, [NO_NODE], 1),
    "It asks for more than the team owns": (queued(START + "insufficient quota for nvidia.com/gpu in flavor t4, request > maximum capacity (4 > 2)"), [], 0),
    "It asks for the wrong GPU type": (queued(START + "flavor t4 doesn't match node affinity"), [], 0),
    "The GPU machines are out for repair": (queued(START + "untolerated taint {gpu-lab/gpu-health failed NoSchedule <nil>} in flavor t4"), [], 0),
    "Another team is giving GPUs back": (queued(FULL + ". Pending the preemption of 1 workload(s)"), [], 2),
}
HELPS = {"yes": ("Waiting will help", "ok"), "no": ("Waiting won't help", "bad"), "maybe": ("Waiting may help", "unsure")}

intro("“Just wait.” But waiting would never help.",
      "Many teams share the same GPUs. When a job doesn't start, everyone sees the same word: *Pending*. Sometimes the right thing is to "
      "wait. Sometimes the job would still be waiting next year.")
what = st.selectbox("Why isn't it starting?", list(SITUATIONS), index=2)
workload, pods, used = SITUATIONS[what]
team = {"spec": {"clusterQueue": "team-a"}}
queue = {"spec": {"resourceGroups": [{"flavors": [{"name": "t4", "resources": [{"name": "nvidia.com/gpu", "nominalQuota": "2"}]}]}]},
         "status": {"conditions": [cond("Active")], "flavorsUsage": [{"name": "t4", "resources": [{"name": "nvidia.com/gpu", "total": str(used)}]}]}}
r = explain(JOB, workload, pods, team, queue)
word, kind = HELPS[r["waiting_helps"]]
step = r["next_step"].split(" (docs/")[0]
pair(side("Kubernetes says", "Pending", "plain", [r["reason"]]),
     side("This tool says", word, kind, [f"{step}." if not step.endswith(".") else step],
          [("Who can fix it", r["owner"] if r["owner"] != "-" else "nobody has to"), ("GPUs in use", f"{used} of 2")]))
st.markdown("“No quota left” and “no machine fits” look the same from outside, but they need different people. More quota won't fix a broken "
            "machine, and a new machine won't fix a job that asks for too much.")
footer("hybrid-training-platform", "the explanation. It is the project's own code, reading the same records Kubernetes and the Kueue job queue keep.",
       "these six jobs. I wrote their records by hand from Kueue's own message texts; they weren't captured from a cluster yet.",
       {"The explanation, in one file": "https://github.com/Jeeeiiiiiii/hybrid-training-platform/blob/ly/why-waiting/gpuplat/why.py"})
