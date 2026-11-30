#!/usr/bin/env python3
"""Scrape PostgreSQL CVE severity ratings into a local CSV.

The project's security fixes carry CVE ids (extracted downstream from the
release notes), but the notes give no severity. PostgreSQL publishes the
authoritative CVSS v3 base score and vector for every one of its CVEs on
its own security page — the primary source, mirroring the release-notes
and mailing-list scrapers.

Writes one raw dataset:

- data/raw/cve_severity.csv   one row per published PostgreSQL CVE
                              (id, component, CVSS v3 base score + vector)

Raw data only — the NONE/LOW/MEDIUM/HIGH/CRITICAL band is DERIVED from the
base score in the transform (stg_cve_severity), not here. The page lists
CVEs only for currently-supported majors and drops a major's CVEs when it
reaches end of life, so a re-run merges: every CVE the page lists is
written as listed, and a CVE already in the file that the page no longer
lists keeps its row. CVEs whose majors were retired before the first
scrape (e.g. the 2012/2017 ids) have no row; the downstream join
left-joins and records the gap. Takes no arguments.
"""

import csv
import re
import sys
from pathlib import Path
from typing import TypedDict

import requests
from bs4 import BeautifulSoup, Tag

from pg_analysis.paths import DATA_RAW

SECURITY_URL = "https://www.postgresql.org/support/security/"

CVE_RE = re.compile(r"CVE-\d{4}-\d+")
# A full CVSS v3 base vector, as it appears both in the cell text and in the
# NVD calculator link's ?vector= parameter.
VECTOR_RE = re.compile(r"AV:[NALP]/AC:[LH]/PR:[NLH]/UI:[NR]/S:[UC]/C:[NLH]/I:[NLH]/A:[NLH]")
# The base score is the only decimal in the Component & CVSS cell.
SCORE_RE = re.compile(r"\b(\d{1,2}\.\d)\b")
# Index of the "Component <base score> <vector>" cell in a CVE table row.
CVSS_CELL = 3


class CveRow(TypedDict):
    "One row of cve_severity.csv."

    cve_id: str
    component: str
    cvss_base_score: str
    cvss_vector: str


def _cell_text(cell: Tag) -> str:
    return cell.get_text(" ", strip=True)


def parse_rows(html: str) -> list[CveRow]:
    """Parse the security page's CVE table (verbatim fields, no derivation)."""
    soup = BeautifulSoup(html, "lxml")
    tables = soup.find_all("table")
    if not tables:
        msg = "no tables found on the security page — layout changed?"
        raise RuntimeError(msg)

    rows: list[CveRow] = []
    # The first table is the CVE list; its Reference column links each CVE.
    body_rows = tables[0].find_all("tr")[1:]
    for tr in body_rows:
        cells = tr.find_all(["td", "th"])
        if len(cells) <= CVSS_CELL:
            continue
        cve_match = CVE_RE.search(_cell_text(cells[0]))
        if cve_match is None:
            continue

        # e.g. "core server 8.8 AV:N/AC:L/PR:L/UI:N/S:U/C:H/I:H/A:H".
        cvss_cell = cells[CVSS_CELL]
        text = _cell_text(cvss_cell)
        link = cvss_cell.find("a", href=True)
        raw_href = link["href"] if isinstance(link, Tag) else ""
        href = raw_href if isinstance(raw_href, str) else ""

        score_match = SCORE_RE.search(text)
        vector_match = VECTOR_RE.search(text) or VECTOR_RE.search(href)
        component = text[: score_match.start()].strip() if score_match else text

        rows.append(
            {
                "cve_id": cve_match.group(),
                "component": component,
                "cvss_base_score": score_match.group(1) if score_match else "",
                "cvss_vector": vector_match.group() if vector_match else "",
            }
        )
    return rows


def merge_rows(previous: list[CveRow], listed: list[CveRow]) -> list[CveRow]:
    """The page's rows, plus every previous row the page no longer lists, by cve_id."""
    merged = {row["cve_id"]: row for row in previous}
    merged.update((row["cve_id"], row) for row in listed)
    return sorted(merged.values(), key=lambda r: r["cve_id"])


def _read_previous(path: Path) -> list[CveRow]:
    if not path.exists():
        return []
    with open(path, newline="") as f:
        return [
            {
                "cve_id": r["cve_id"],
                "component": r["component"],
                "cvss_base_score": r["cvss_base_score"],
                "cvss_vector": r["cvss_vector"],
            }
            for r in csv.DictReader(f)
        ]


def main() -> None:
    DATA_RAW.mkdir(parents=True, exist_ok=True)
    html = requests.get(SECURITY_URL, timeout=30).text
    listed = parse_rows(html)
    if not listed:
        print("no CVE rows parsed — aborting without overwriting", file=sys.stderr)
        raise SystemExit(1)

    out = DATA_RAW / "cve_severity.csv"
    rows = merge_rows(_read_previous(out), listed)
    scored = sum(1 for r in rows if r["cvss_base_score"])
    with open(out, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["cve_id", "component", "cvss_base_score", "cvss_vector"])
        writer.writeheader()
        writer.writerows(rows)
    print(
        f"Wrote {len(rows)} CVEs ({scored} with a base score; {len(rows) - len(listed)} "
        f"no longer listed, kept) -> {out}"
    )


if __name__ == "__main__":
    main()
