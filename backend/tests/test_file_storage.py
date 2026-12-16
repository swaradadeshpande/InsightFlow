import io
from pathlib import Path

import pandas as pd
import pytest
from starlette.datastructures import UploadFile

from app.services.file_storage import UploadError, save_upload

MB = 1024 * 1024


def make_upload(data: bytes, filename: str) -> UploadFile:
    return UploadFile(file=io.BytesIO(data), filename=filename)


def test_csv_is_saved_under_a_generated_name(tmp_path):
    stored = save_upload(make_upload(b"a,b\n1,2\n", "../../evil name.csv"), tmp_path, MB)
    assert stored.stored_filename.endswith(".csv")
    assert "evil" not in stored.stored_filename
    assert stored.original_filename == "evil name.csv"  # path parts stripped for display
    assert (tmp_path / stored.stored_filename).exists()
    assert list(tmp_path.glob("*.tmp")) == []  # temp file cleaned up


def test_unsupported_extension_is_rejected(tmp_path):
    with pytest.raises(UploadError):
        save_upload(make_upload(b"MZ...", "program.exe"), tmp_path, MB)


def test_oversized_file_is_rejected_and_nothing_is_left_behind(tmp_path):
    with pytest.raises(UploadError) as exc:
        save_upload(make_upload(b"a,b\n" + b"1,2\n" * 1000, "big.csv"), tmp_path, 100)
    assert exc.value.status_code == 413
    assert list(Path(tmp_path).iterdir()) == []


def test_empty_file_is_rejected(tmp_path):
    with pytest.raises(UploadError):
        save_upload(make_upload(b"", "empty.csv"), tmp_path, MB)


def test_windows_1252_csv_is_converted_to_utf8(tmp_path):
    data = "city,price\nPune,₹5\nCafé,3\n".encode("cp1252", errors="replace")
    stored = save_upload(make_upload(data, "excel_export.csv"), tmp_path, MB)
    text = (tmp_path / stored.stored_filename).read_text(encoding="utf-8")
    assert "Café" in text


def test_semicolon_csv_becomes_comma_csv_and_keeps_leading_zeros(tmp_path):
    stored = save_upload(make_upload(b"id;name\n007;Asha\n010;Ravi\n", "semi.csv"), tmp_path, MB)
    lines = (tmp_path / stored.stored_filename).read_text(encoding="utf-8").splitlines()
    assert lines == ["id,name", "007,Asha", "010,Ravi"]


def test_xlsx_is_converted_to_csv(tmp_path):
    buffer = io.BytesIO()
    pd.DataFrame({"region": ["N", "S"], "sales": [10, 20]}).to_excel(buffer, index=False)
    stored = save_upload(make_upload(buffer.getvalue(), "sales.xlsx"), tmp_path, MB)
    assert stored.file_type == "xlsx"
    frame = pd.read_csv(tmp_path / stored.stored_filename)
    assert list(frame.columns) == ["region", "sales"]
    assert len(frame) == 2


def test_corrupt_xlsx_is_rejected(tmp_path):
    with pytest.raises(UploadError):
        save_upload(make_upload(b"this is not a zip file", "broken.xlsx"), tmp_path, MB)
