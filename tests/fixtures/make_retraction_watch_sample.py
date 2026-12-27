"""Invented Retraction Watch rows for software tests only. Never used for training."""
import csv
import os
import sys

COLUMNS = ("Record ID,Title,Subject,Institution,Journal,Publisher,Country,Author,URLS,ArticleType,RetractionDate,"
           "RetractionDOI,RetractionPubMedID,OriginalPaperDate,OriginalPaperDOI,OriginalPaperPubMedID,RetractionNature,"
           "Reason,Paywalled,Notes").split(",")


def row(record_id, doi, published, retracted, journal="Test Journal", nature="Retraction"):
    values = dict.fromkeys(COLUMNS, "")
    values.update({"Record ID": record_id, "Title": f"Test paper {record_id}", "Journal": journal, "Publisher": "Test Press",
                   "ArticleType": "Research Article;", "RetractionDate": retracted, "OriginalPaperDate": published,
                   "OriginalPaperDOI": doi, "RetractionDOI": f"{doi}.r1", "RetractionNature": nature, "Reason": "+Test Reason;"})
    return values


ROWS = [
    row(1, "10.5555/in-window", "1/15/2015 0:00", "6/1/2018 0:00"),
    row(2, "10.5555/too-early", "1/15/2015 0:00", "6/1/2016 0:00"),
    row(3, "10.5555/too-late", "1/15/2015 0:00", "6/1/2021 0:00"),
    row(4, "10.5555/concern", "1/15/2015 0:00", "6/1/2018 0:00", nature="Expression of concern"),
    row(5, "10.5555/twice", "1/15/2015 0:00", "9/1/2019 0:00"),
    row(6, "10.5555/twice", "1/15/2015 0:00", "3/1/2018 0:00"),
    row(7, "10.5555/other-journal", "1/15/2015 0:00", "3/1/2018 0:00", journal="Another Journal"),
    row(8, "10.5555/latest", "1/15/2020 0:00", "4/23/2024 0:00", journal="Another Journal"),
]


def write(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, COLUMNS)
        writer.writeheader()
        writer.writerows(ROWS)


if __name__ == "__main__":
    write(os.path.abspath(sys.argv[1]))
