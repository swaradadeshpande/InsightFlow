import io

import pandas as pd

from tests.conftest import make_user

CSV_BYTES = b"region,sales\nNorth,100\nSouth,250\nEast,80\n"


def upload(client, headers, data=CSV_BYTES, filename="sales.csv"):
    return client.post("/api/datasets", headers=headers, files={"file": (filename, data)})


def test_upload_requires_login(client):
    res = client.post("/api/datasets", files={"file": ("a.csv", CSV_BYTES)})
    assert res.status_code == 401


def test_upload_returns_profile(client, auth_headers):
    res = upload(client, auth_headers)
    assert res.status_code == 201
    body = res.json()
    assert body["original_filename"] == "sales.csv"
    assert body["row_count"] == 3 and body["column_count"] == 2
    names = [c["name"] for c in body["profile"]["columns"]]
    assert names == ["region", "sales"]
    assert "stored_filename" not in body  # server-side detail stays server-side


def test_upload_rejects_wrong_type(client, auth_headers):
    res = upload(client, auth_headers, data=b"hello", filename="notes.txt")
    assert res.status_code == 400


def test_upload_rejects_too_large(client, auth_headers, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "max_upload_mb", 0)
    res = upload(client, auth_headers)
    assert res.status_code == 413


def test_xlsx_upload_works(client, auth_headers):
    buffer = io.BytesIO()
    pd.DataFrame({"a": [1, 2], "b": ["x", "y"]}).to_excel(buffer, index=False)
    res = upload(client, auth_headers, data=buffer.getvalue(), filename="book.xlsx")
    assert res.status_code == 201
    assert res.json()["file_type"] == "xlsx"


def test_list_and_get(client, auth_headers):
    created = upload(client, auth_headers).json()
    listing = client.get("/api/datasets", headers=auth_headers).json()
    assert [d["id"] for d in listing] == [created["id"]]
    detail = client.get(f"/api/datasets/{created['id']}", headers=auth_headers)
    assert detail.status_code == 200


def test_preview_returns_rows(client, auth_headers):
    created = upload(client, auth_headers).json()
    res = client.get(f"/api/datasets/{created['id']}/preview?limit=2", headers=auth_headers)
    body = res.json()
    assert body["columns"] == ["region", "sales"]
    assert body["rows"] == [["North", 100], ["South", 250]]
    assert body["total_rows"] == 3 and body["shown_rows"] == 2


def test_users_cannot_see_each_others_datasets(client, auth_headers):
    created = upload(client, auth_headers).json()
    other = make_user(client, email="other@example.com")

    assert client.get("/api/datasets", headers=other).json() == []
    for path in (f"/api/datasets/{created['id']}", f"/api/datasets/{created['id']}/preview"):
        assert client.get(path, headers=other).status_code == 404
    assert client.delete(f"/api/datasets/{created['id']}", headers=other).status_code == 404


def test_delete_removes_record_and_file(client, auth_headers, tmp_path):
    created = upload(client, auth_headers).json()
    uploads = tmp_path / "uploads"
    assert len(list(uploads.glob("*.csv"))) == 1

    res = client.delete(f"/api/datasets/{created['id']}", headers=auth_headers)
    assert res.status_code == 204
    assert list(uploads.glob("*.csv")) == []
    assert client.get(f"/api/datasets/{created['id']}", headers=auth_headers).status_code == 404


def test_failed_upload_leaves_no_files_behind(client, auth_headers, tmp_path):
    upload(client, auth_headers, data=b"a,b,c\n", filename="headers_only.csv")  # no data rows
    uploads = tmp_path / "uploads"
    assert list(uploads.iterdir()) == []
