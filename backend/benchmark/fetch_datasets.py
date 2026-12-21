"""python -m benchmark.fetch_datasets   (downloads the public datasets once)"""
import sys

from benchmark.datasets import fetch_public_datasets


def main() -> int:
    force = "--force" in sys.argv
    try:
        for line in fetch_public_datasets(force=force):
            print(line)
    except Exception as exc:  # network problems, checksum mismatch...
        print(f"Could not fetch the datasets: {exc}")
        return 1
    print("Done. Now run:  python -m benchmark.run --check-only")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
