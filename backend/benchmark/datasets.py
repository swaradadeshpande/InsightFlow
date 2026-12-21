"""The datasets used by the benchmark.

  - "sales": the 1,500-row InsightFlow sample sales file. It ships with the project (data/sales.csv).
  - "titanic", "tips", "penguins": small, well-known public datasets. They are NOT bundled; run
        python -m benchmark.fetch_datasets
    to download them once from the seaborn-data repository (https://github.com/mwaskom/seaborn-data).
    Each file is checked against a SHA-256 checksum, so the expected answers in cases.py are only ever
    compared against the exact data they were computed from. Check the original sources' terms before
    redistributing any of these files.
"""
import hashlib
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

BENCH_DIR = Path(__file__).resolve().parent
DATA_DIR = BENCH_DIR / "data"
PUBLIC_DIR = DATA_DIR / "public"
_BASE_URL = "https://raw.githubusercontent.com/mwaskom/seaborn-data/master/"


@dataclass(frozen=True)
class BenchDataset:
    name: str
    description: str
    path: Path
    rows: int
    url: str | None = None  # None: bundled with the project
    sha256: str | None = None


DATASETS: dict[str, BenchDataset] = {
    "sales": BenchDataset("sales", "InsightFlow sample sales (orders, categories, regions, dates)", DATA_DIR / "sales.csv", 1500),
    "titanic": BenchDataset(
        "titanic", "Titanic passengers (survival, class, age, fare)", PUBLIC_DIR / "titanic.csv", 891,
        _BASE_URL + "titanic.csv", "81787d320d7f7b03df935e91de8bd19e11d45c5bbcab86ef4d4a76dc91b7d4f2",
    ),
    "tips": BenchDataset(
        "tips", "Restaurant bills and tips", PUBLIC_DIR / "tips.csv", 244,
        _BASE_URL + "tips.csv", "e54cc4d2ce1bff65d32ca60b3e4b802e06bde1d7e7caf6f796f6bf7370e863b0",
    ),
    "penguins": BenchDataset(
        "penguins", "Palmer penguins (species, island, body measurements)", PUBLIC_DIR / "penguins.csv", 344,
        _BASE_URL + "penguins.csv", "e07636bd8af74260099ea2f8678e2eabbf35def579940cc76f67061ee16c06c1",
    ),
}


class DatasetMissing(Exception):
    pass


def is_available(name: str) -> bool:
    return DATASETS[name].path.exists()


def dataset_path(name: str) -> Path:
    dataset = DATASETS[name]
    if not dataset.path.exists():
        raise DatasetMissing(
            f'The "{name}" dataset has not been downloaded yet. Run:  python -m benchmark.fetch_datasets'
        )
    return dataset.path


def load_frame(name: str) -> pd.DataFrame:
    """The dataset as pandas, used only to compute the expected answers."""
    frame = pd.read_csv(dataset_path(name))
    if name == "sales":
        frame["Order_Date"] = pd.to_datetime(frame["Order_Date"])
    return frame


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fetch_public_datasets(force: bool = False) -> list[str]:
    """Download the public datasets, verifying checksums. Returns human-readable status lines."""
    PUBLIC_DIR.mkdir(parents=True, exist_ok=True)
    lines = []
    for dataset in DATASETS.values():
        if dataset.url is None:
            continue
        if dataset.path.exists() and not force and sha256_of(dataset.path) == dataset.sha256:
            lines.append(f"{dataset.name}: already downloaded")
            continue
        request = urllib.request.Request(dataset.url, headers={"User-Agent": "insightflow-benchmark"})
        with urllib.request.urlopen(request, timeout=30) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != dataset.sha256:
            raise RuntimeError(
                f"{dataset.name}: the downloaded file does not match the checksum this benchmark was written for "
                "(the upstream file has probably changed). Not saving it, because the expected answers would no longer be valid."
            )
        dataset.path.write_bytes(data)
        lines.append(f"{dataset.name}: downloaded ({dataset.rows} rows)")
    return lines
