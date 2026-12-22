"""Run project unit tests before the main conversation hands back control."""

import json
import subprocess
import sys
from pathlib import Path


def main() -> None:
    event = json.load(sys.stdin)
    root = Path(__file__).resolve().parents[2]

    try:
        # Keep stdout reserved for the Codex hook response.
        result = subprocess.run(
            ["make", "test-unit"], cwd=root, stdout=sys.stderr, check=False
        )
        if result.returncode == 0:
            print("{}")
            return
        failure = f"make test-unit failed with exit status {result.returncode}."
    except OSError as error:
        failure = f"Could not run make test-unit: {error}"

    if event.get("stop_hook_active"):
        response = {"systemMessage": f"Unit tests still could not pass. {failure}"}
    else:
        response = {
            "decision": "block",
            "reason": (
                f"{failure} Re-run make test-unit to inspect the failure. "
                "Address failures within the current task's scope and report "
                "any remaining failures in the final response."
            ),
        }
    print(json.dumps(response))


if __name__ == "__main__":
    main()
