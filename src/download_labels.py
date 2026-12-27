"""
Download the public Retraction Watch dataset, published by Crossref.

    python -m src.download_labels            # keeps an existing file
    python -m src.download_labels --replace

A newer snapshot changes the labels. Rebuild the dataset and retrain after replacing it; the
manifest records the checksum of the file that was used.
"""
import argparse
import os

import requests

from src.config import API_HEADERS, RETRACTION_WATCH_RAW_PATH

URL = "https://gitlab.com/crossref/retraction-watch-data/-/raw/main/retraction_watch.csv"
REQUIRED = ("Record ID", "OriginalPaperDOI", "RetractionDate", "RetractionNature")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--replace", action="store_true")
    if os.path.exists(RETRACTION_WATCH_RAW_PATH) and not parser.parse_args().replace:
        raise SystemExit(f"{RETRACTION_WATCH_RAW_PATH} already exists. Use --replace to update it.")
    os.makedirs(os.path.dirname(RETRACTION_WATCH_RAW_PATH), exist_ok=True)
    partial = RETRACTION_WATCH_RAW_PATH + ".part"
    with requests.get(URL, stream=True, timeout=60, headers=API_HEADERS) as response:
        response.raise_for_status()
        with open(partial, "wb") as handle:
            for chunk in response.iter_content(1 << 20):
                handle.write(chunk)
    with open(partial, encoding="utf-8", errors="replace") as handle:
        header = handle.readline()
    if not all(name in header for name in REQUIRED):
        os.remove(partial)
        raise SystemExit("The downloaded file does not look like the Retraction Watch dataset.")
    os.replace(partial, RETRACTION_WATCH_RAW_PATH)
    print(f"Saved {RETRACTION_WATCH_RAW_PATH}")


if __name__ == "__main__":
    main()
