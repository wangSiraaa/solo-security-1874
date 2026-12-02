"""Self-contained test runner (stdlib only; pytest is not available offline).

Run:  python3 -m tests.run_tests
Each ``test_*`` function is executed and a summary printed.  Exit code 1 on
any failure.
"""

from __future__ import annotations

import sys
import traceback


def main() -> int:
    import importlib

    modules = ("tests.test_suite", "tests.test_relocation")
    tests = []
    for mod_name in modules:
        mod = importlib.import_module(mod_name)
        tests.extend(
            (f"{mod_name.split('.')[-1]}.{name}", fn)
            for name, fn in sorted(vars(mod).items())
            if name.startswith("test_") and callable(fn)
        )
    failures = []
    for name, fn in tests:
        try:
            fn()
            print(f"PASS {name}")
        except Exception:  # noqa: BLE001
            failures.append(name)
            print(f"FAIL {name}")
            traceback.print_exc()
    print(f"\n{len(tests) - len(failures)}/{len(tests)} passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
