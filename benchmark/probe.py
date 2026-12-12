"""Run batches of CLI inputs in separate temporary projects and return observations.

This file also runs from stdin inside a networkless container. It receives
source text and inputs only. Expected answers never enter the sandbox.
"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def replay(source, sequences):
    observations = []
    for sequence in sequences:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            (path / "app.py").write_text(source, encoding="utf-8")
            events = []
            for args, payload in sequence:
                try:
                    result = subprocess.run(
                        [sys.executable, "-I", "-B", "app.py", *args],
                        cwd=folder, input=json.dumps(payload).encode(),
                        capture_output=True, timeout=2,
                    )
                    events.append({
                        "exit": result.returncode,
                        "out": result.stdout[:4096].decode("utf-8", errors="replace"),
                        "error": result.stderr[-512:].decode("utf-8", errors="replace"),
                    })
                except subprocess.TimeoutExpired:
                    events.append({"timeout": True})
                    break
            state = path / "state.json"
            saved = None
            if state.is_file() and not state.is_symlink() and state.stat().st_size < 256:
                saved = state.read_bytes().decode("utf-8", errors="replace")
            observations.append({"events": events, "saved": saved})
    return observations


if __name__ == "__main__":
    print(json.dumps(replay(**json.load(sys.stdin))))
