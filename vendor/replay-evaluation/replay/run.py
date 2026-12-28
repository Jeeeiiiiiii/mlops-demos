"""Score a model on recorded scenes, and refuse to report a score unless every scene counted exactly once.

    python -m replay.run evaluate  manifest.json inputs/ results/ --model a      score what isn't scored yet
    python -m replay.run report    manifest.json results/ --model a              the score, or INVALID

A manifest lists the scenes the evaluation is supposed to cover, with a hash of each input. It is written
before the run, so a scene that disappears is noticed. Each scene's result is one file, named after the
scene and written in one step, so a retry can't add a second copy and a crash can't leave half a file.
Exit codes: 0 valid, 1 some scenes failed (evaluate), 2 the manifest can't be used, 3 INVALID (report).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
from pathlib import Path

# The toy "models": a detection counts when its confidence reaches the threshold.
MODELS = {"a": 0.5, "b": 0.35}
EVALUATOR = "1"      # change this when the scoring rule changes; older results then stop counting


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def make_manifest(inputs: Path) -> dict:
    """Run once, when the scene list is agreed on. Not part of an evaluation."""
    return {"scenes": {p.stem: sha(p.read_bytes()) for p in sorted(inputs.glob("*.json"))}}


def _no_repeats(pairs: list) -> dict:
    """JSON keeps the last of two equal names without a word; a scene would disappear from the list."""
    names = [k for k, _ in pairs]
    if len(set(names)) != len(names):
        raise ValueError(f"listed twice: {sorted({n for n in names if names.count(n) > 1})}")
    return dict(pairs)


def load_manifest(path: Path) -> dict:
    try:
        m = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_no_repeats)
    except RecursionError:
        raise ValueError("not a manifest") from None
    if not isinstance(m, dict) or not isinstance(m.get("scenes"), dict) or not m["scenes"]:
        raise ValueError("the manifest lists no scenes")
    hashes = list(m["scenes"].values())
    same = sorted(s for s, h in m["scenes"].items() if hashes.count(h) > 1)
    if same:
        raise ValueError(f"the same recording under several names would count more than once: {same}")
    bad = [s for s in m["scenes"] if not re.fullmatch(r"[A-Za-z0-9_-]+", s)]
    if bad:
        raise ValueError(f"scene names must be plain file names: {bad}")
    return m


def key(model: str, input_sha: str) -> str:
    """What a result is a result of. If any of it changes, the result is out of date."""
    return sha(json.dumps([model, MODELS[model], EVALUATOR, input_sha]).encode())


def digest(r: dict) -> str:
    """Notices a damaged or edited result. Not a signature: someone who wants to forge one can."""
    return sha(json.dumps([r["scene"], r["key"], r["tp"], r["fp"], r["fn"]]).encode())


def score(scene: dict, threshold: float) -> dict:
    """Count right, wrong and missed objects in one scene. Refuses input it would otherwise count wrongly."""
    objects, detections = scene["objects"], scene["detections"]
    if not isinstance(objects, list) or not all(isinstance(o, str) for o in objects) or len(set(objects)) != len(objects):
        raise ValueError("objects must be a list of different names")
    if not isinstance(detections, list):
        raise ValueError("detections must be a list")
    for d in detections:
        c = d["confidence"]
        if type(c) not in (int, float) or not math.isfinite(c) or not 0 <= c <= 1 or not isinstance(d["object"], str):
            raise ValueError(f"bad detection: {d}")
    kept = [d for d in scene["detections"] if d["confidence"] >= threshold]
    tp = len({d["object"] for d in kept if d["object"] in scene["objects"]})
    return {"tp": tp, "fp": len(kept) - tp, "fn": len(scene["objects"]) - tp}


def state(manifest: dict, results: Path, model: str) -> tuple[dict[str, dict], dict[str, str]]:
    """(usable results, why each other scene has none)."""
    good, problems = {}, {}
    for scene, input_sha in manifest["scenes"].items():
        path = results / model / f"{scene}.json"
        try:
            r = json.loads(path.read_text(encoding="utf-8"))
            counts = [r[k] for k in ("tp", "fp", "fn")]
            intact = r["digest"] == digest(r)
        except FileNotFoundError:
            problems[scene] = "no result"
            continue
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            problems[scene] = "unreadable result"
            continue
        if r.get("scene") != scene or r.get("key") != key(model, input_sha):
            problems[scene] = "result is for a different scene, input, model or evaluator"
        elif not intact:
            problems[scene] = "the result was changed after it was written"
        elif any(type(c) is not int or c < 0 for c in counts):
            problems[scene] = "impossible counts"
        else:
            good[scene] = r
    return good, problems


def evaluate(manifest: dict, inputs: Path, results: Path, model: str) -> tuple[list[str], dict[str, str]]:
    """Score only the scenes without a usable result. Returns (scored now, failures)."""
    _, todo = state(manifest, results, model)
    out = results / model
    out.mkdir(parents=True, exist_ok=True)
    done, failed = [], {}
    for scene in todo:
        try:
            data = (inputs / f"{scene}.json").read_bytes()
            if sha(data) != manifest["scenes"][scene]:
                raise ValueError("input differs from the manifest")
            r = {"scene": scene, "key": key(model, manifest["scenes"][scene]), **score(json.loads(data), MODELS[model])}
        except FileNotFoundError:
            failed[scene] = "input is missing"
            continue
        except (OSError, ValueError, KeyError, TypeError, RecursionError) as e:
            failed[scene] = f"{type(e).__name__}: {e}"      # keep going: one bad scene shouldn't cost the rest
            continue
        tmp = out / f"{scene}.tmp{os.getpid()}"
        tmp.write_text(json.dumps(r | {"digest": digest(r)}), encoding="utf-8")
        try:
            os.replace(tmp, out / f"{scene}.json")
        except OSError as e:
            tmp.unlink()
            failed[scene] = f"can't write the result: {type(e).__name__}"
            continue
        done.append(scene)
    return done, failed


def recall(rows) -> float | None:
    rows = list(rows)
    found, total = sum(r["tp"] for r in rows), sum(r["tp"] + r["fn"] for r in rows)
    return found / total if total else None


def report(manifest: dict, results: Path, model: str) -> dict:
    good, problems = state(manifest, results, model)
    out = {"model": model, "manifest": sha(json.dumps(manifest, sort_keys=True).encode()),
           "evaluator": EVALUATOR, "expected": len(manifest["scenes"]), "counted": len(good)}
    if problems:                    # no score at all: a number here would be read as the result
        return out | {"verdict": "INVALID", "problems": problems}
    value = recall(good.values())
    if value is None:
        return out | {"verdict": "INVALID", "problems": {"(all)": "there were no objects to find"}}
    return out | {"verdict": "VALID", "recall": round(value, 4)}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="replay.run")
    sub = p.add_subparsers(dest="command", required=True)
    for name, folders in (("evaluate", ("inputs", "results")), ("report", ("results",))):
        s = sub.add_parser(name)
        for folder in ("manifest", *folders):
            s.add_argument(folder, type=Path)
        s.add_argument("--model", choices=sorted(MODELS), required=True)
    a = p.parse_args(argv)
    try:
        manifest = load_manifest(a.manifest)
    except (OSError, ValueError) as e:
        print(f"can't use {a.manifest.name}: {e}", file=sys.stderr)
        return 2
    if a.command == "evaluate":
        done, failed = evaluate(manifest, a.inputs, a.results, a.model)
        print(json.dumps({"scored": done, "failed": failed}))
        return 1 if failed else 0
    r = report(manifest, a.results, a.model)
    print(json.dumps(r))
    return 0 if r["verdict"] == "VALID" else 3


if __name__ == "__main__":
    sys.exit(main())
