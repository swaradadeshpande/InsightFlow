import hashlib

import pytest

from benchmark import datasets
from benchmark.datasets import BenchDataset, DatasetMissing, dataset_path, fetch_public_datasets
from benchmark.fetch_datasets import main as fetch_main

PAYLOAD = b"a,b\n1,2\n3,4\n"
GOOD_SHA = hashlib.sha256(PAYLOAD).hexdigest()


class FakeResponse:
    def __init__(self, data):
        self.data = data

    def read(self):
        return self.data

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


@pytest.fixture()
def registry(tmp_path, monkeypatch):
    """A tiny registry pointing at a temporary folder, so no real download ever happens."""
    public = tmp_path / "public"
    monkeypatch.setattr(datasets, "PUBLIC_DIR", public)
    table = {
        "bundled": BenchDataset("bundled", "ships with the project", tmp_path / "bundled.csv", 2),
        "remote": BenchDataset("remote", "downloaded", public / "remote.csv", 2, "https://example.invalid/remote.csv", GOOD_SHA),
    }
    monkeypatch.setattr(datasets, "DATASETS", table)
    return table


def test_a_missing_dataset_says_exactly_how_to_get_it(registry):
    with pytest.raises(DatasetMissing, match="python -m benchmark.fetch_datasets"):
        dataset_path("remote")


def test_download_saves_the_file_and_skips_bundled_datasets(registry, monkeypatch):
    requested = []
    monkeypatch.setattr(datasets.urllib.request, "urlopen", lambda request, timeout: requested.append(request.full_url) or FakeResponse(PAYLOAD))
    assert fetch_public_datasets() == ["remote: downloaded (2 rows)"]
    assert requested == ["https://example.invalid/remote.csv"]
    assert registry["remote"].path.read_bytes() == PAYLOAD


def test_an_already_downloaded_valid_file_is_not_downloaded_again(registry, monkeypatch):
    registry["remote"].path.parent.mkdir(parents=True)
    registry["remote"].path.write_bytes(PAYLOAD)
    monkeypatch.setattr(datasets.urllib.request, "urlopen", lambda *a, **k: pytest.fail("should not download"))
    assert fetch_public_datasets() == ["remote: already downloaded"]


def test_a_corrupted_local_file_is_replaced(registry, monkeypatch):
    registry["remote"].path.parent.mkdir(parents=True)
    registry["remote"].path.write_bytes(b"corrupted")
    monkeypatch.setattr(datasets.urllib.request, "urlopen", lambda request, timeout: FakeResponse(PAYLOAD))
    assert fetch_public_datasets() == ["remote: downloaded (2 rows)"]
    assert registry["remote"].path.read_bytes() == PAYLOAD


def test_a_download_that_does_not_match_the_checksum_is_refused_and_not_saved(registry, monkeypatch):
    monkeypatch.setattr(datasets.urllib.request, "urlopen", lambda request, timeout: FakeResponse(b"a,b\n9,9\n"))
    with pytest.raises(RuntimeError, match="does not match the checksum"):
        fetch_public_datasets()
    assert not registry["remote"].path.exists()


def test_the_fetch_command_reports_success_and_failure(registry, monkeypatch, capsys):
    monkeypatch.setattr(datasets.urllib.request, "urlopen", lambda request, timeout: FakeResponse(PAYLOAD))
    monkeypatch.setattr("sys.argv", ["fetch"])
    assert fetch_main() == 0 and "Done." in capsys.readouterr().out

    def offline(request, timeout):
        raise OSError("no internet")

    registry["remote"].path.unlink()
    monkeypatch.setattr(datasets.urllib.request, "urlopen", offline)
    assert fetch_main() == 1 and "Could not fetch the datasets: no internet" in capsys.readouterr().out
