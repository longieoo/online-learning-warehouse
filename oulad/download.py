"""Deterministic downloader and checksum verifier for the OULAD dataset (CC BY 4.0)."""

import hashlib
from pathlib import Path
import urllib.request
import zipfile

OULAD_URL = "https://ndownloader.figshare.com/files/8606371"
OULAD_DOI = "10.6084/m9.figshare.5081998.v1"
OULAD_LICENSE = "CC BY 4.0"
OULAD_CITATION = (
    "Kuzilek, J., Hlosta, M., & Zdrahal, Z. (2017). "
    "Open University Learning Analytics Dataset. Scientific Data, 4, 170171. "
    "https://doi.org/10.1038/sdata.2017.171"
)
OULAD_ZIP_NAME = "anonymisedData.zip"
OULAD_ZIP_MD5 = "7412686fd77cf0e0ee1e8c3e9b354308"
OULAD_CSV_FILES = (
    "courses.csv",
    "assessments.csv",
    "vle.csv",
    "studentInfo.csv",
    "studentRegistration.csv",
    "studentAssessment.csv",
    "studentVle.csv",
)


def file_md5(path):
    digest = hashlib.md5()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def extracted_paths(raw_dir):
    root = Path(raw_dir)
    return {name: root / name for name in OULAD_CSV_FILES}


def validate_csv_dir(raw_dir):
    paths = extracted_paths(raw_dir)
    missing = [
        name for name, path in paths.items() if not path.is_file() or path.stat().st_size == 0
    ]
    if missing:
        raise FileNotFoundError(
            "Missing or empty OULAD CSV files in " + str(raw_dir) + ": " + ", ".join(missing)
        )
    return paths


def ensure_oulad_raw(raw_dir, skip_download=False, url=OULAD_URL, expected_md5=OULAD_ZIP_MD5):
    """Download, verify MD5, and extract the 7 OULAD CSV files if not already present."""
    root = Path(raw_dir)
    root.mkdir(parents=True, exist_ok=True)
    paths = extracted_paths(root)
    if all(path.is_file() and path.stat().st_size > 0 for path in paths.values()):
        return paths

    if skip_download:
        return validate_csv_dir(root)

    zip_path = root / OULAD_ZIP_NAME
    need_download = True
    if zip_path.is_file() and zip_path.stat().st_size > 0:
        actual = file_md5(zip_path)
        if actual == expected_md5:
            need_download = False
        else:
            zip_path.unlink()

    if need_download:
        print(f"[oulad] Downloading {OULAD_ZIP_NAME} ({OULAD_LICENSE}, {OULAD_DOI})...", flush=True)
        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": "online-learning-warehouse/1.0 (+https://github.com/longieoo/online-learning-warehouse)"
            },
        )
        tmp_zip = root / f".{OULAD_ZIP_NAME}.tmp"
        with urllib.request.urlopen(request, timeout=300) as response, tmp_zip.open("wb") as out:
            while chunk := response.read(1024 * 1024):
                out.write(chunk)
        tmp_zip.replace(zip_path)
        actual = file_md5(zip_path)
        if actual != expected_md5:
            zip_path.unlink(missing_ok=True)
            raise RuntimeError(
                f"OULAD archive checksum mismatch: got {actual}, expected {expected_md5}"
            )
        print(f"[oulad] Verified MD5 {actual}. Extracting CSVs...", flush=True)

    with zipfile.ZipFile(zip_path, "r") as archive:
        for member in archive.infolist():
            filename = Path(member.filename).name
            if member.is_dir() or filename not in OULAD_CSV_FILES:
                continue
            target = root / filename
            with archive.open(member, "r") as src, target.open("wb") as dst:
                while chunk := src.read(1024 * 1024):
                    dst.write(chunk)

    return validate_csv_dir(root)
