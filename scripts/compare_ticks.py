"""Compare every source tick using named scalar channels and explicit tolerances."""

import argparse
import json
from math import isfinite
from pathlib import Path


def compare(expected, observed, tolerances):
    if not expected or len(expected) != len(observed):
        raise ValueError("Empty or unequal sample ranges")
    for name, value in tolerances.items():
        if not isfinite(value) or value < 0:
            raise ValueError(f"Invalid tolerance for {name}")
    for tick, (left, right) in enumerate(zip(expected, observed, strict=True)):
        if not left or left.keys() != right.keys() or left.keys() != tolerances.keys():
            raise ValueError(f"Channel mismatch at tick {tick}")
        for name in sorted(left):
            a, b = left[name], right[name]
            limit = tolerances[name]
            if not isfinite(a) or not isfinite(b) or abs(a - b) > limit:
                return dict(
                    status="different",
                    tick=tick,
                    channel=name,
                    expected=a,
                    observed=b,
                    tolerance=limit,
                )
    return dict(status="pass", ticks=len(expected), channels=sorted(tolerances))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("expected", "observed", "tolerances"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    report = compare(
        *(
            json.loads(path.read_text())
            for path in (args.expected, args.observed, args.tolerances)
        )
    )
    print(json.dumps(report, sort_keys=True, allow_nan=False))
    return int(report["status"] != "pass")


if __name__ == "__main__":
    raise SystemExit(main())
