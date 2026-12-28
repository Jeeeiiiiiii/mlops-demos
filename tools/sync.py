"""Copy the code the pages run from the project repos next to this one, exactly as committed there.

    python tools/sync.py            copy, and write vendor/SOURCES.json
    python tools/sync.py --check    fail when a copy differs from the commit it says it came from

The pages run the projects' own code, not a rewrite for the demo. The copies are never edited here.
"""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
REPOS = HERE.parent
VENDOR = HERE / "vendor"
SOURCES = {
    "fraud-detection-mlops": ("demo/healthy-but-wrong", ["serving/predict.py", "serving/feedback_store.py"]),
    "llmops-platform": ("grab/failure-owners", [
        "rag/config.py", "rag/llm.py", "rag/release.py", "rag/evaluate.py", "rag/triage.py", "rag/promote.py",
        "eval/golden.yaml", "eval/judge.yaml", "eval/owners.yaml", "releases/r1.yaml", "releases/r2.yaml",
        "prompts/grounded-answer-v1.txt", "prompts/grounded-answer-v2.txt"]),
    "training-preflight": ("main", ["preflight/config.py", "configs/fixed-prompt.toml"]),
    "replay-evaluation": ("main", ["replay/run.py", "scenarios/missing_scene.py"]),
    "hybrid-training-platform": ("ly/why-waiting", ["gpuplat/why.py"]),
}
STORE = '"""Not a copy: this demo has no database, and the functions it calls never use one."""\n'


def git(repo: str, *args: str) -> bytes:
    return subprocess.run(["git", "-C", str(REPOS / repo), *args], check=True, capture_output=True).stdout


def sha(data: bytes) -> str:
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def corpus_index(commit: str) -> str:
    """The label file is 4 MB; the page only needs which drugs and sections it covers."""
    sys.path.insert(0, str(VENDOR / "llmops-platform"))
    from rag import triage

    snapshot = HERE / "data" / "labels.tmp"
    snapshot.write_bytes(git("llmops-platform", "show", f"{commit}:data/snapshot/labels.jsonl"))
    try:
        corpus = triage.load_corpus(snapshot)
    finally:
        snapshot.unlink()
    return json.dumps({d: {k: sorted(v) for k, v in c.items()} for d, c in sorted(corpus.items())}, indent=0)


def main() -> int:
    if "--check" in sys.argv:
        listed = json.loads((VENDOR / "SOURCES.json").read_text(encoding="utf-8"))
        bad = [f"{repo}/{path}" for repo, s in listed.items() for path, want in s["files"].items()
               if sha((VENDOR / repo / path).read_bytes()) != want]
        print("\n".join(f"changed here: {b}" for b in bad) or "every copy is unchanged")
        return 1 if bad else 0
    listed = {}
    for repo, (branch, files) in SOURCES.items():
        commit = git(repo, "rev-parse", branch).decode().strip()
        listed[repo] = {"branch": branch, "commit": commit, "files": {}}
        for path in files:
            data = git(repo, "show", f"{commit}:{path}")
            target = VENDOR / repo / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            listed[repo]["files"][path] = sha(data)
        print(f"{repo} {commit[:7]} ({branch}): {len(files)} files")
    (VENDOR / "llmops-platform/rag/store.py").write_text(STORE, encoding="utf-8")
    (HERE / "data/corpus.json").write_text(corpus_index(listed["llmops-platform"]["commit"]), encoding="utf-8")
    (VENDOR / "SOURCES.json").write_text(json.dumps(listed, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
