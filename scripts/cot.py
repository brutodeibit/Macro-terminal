#!/usr/bin/env python3
"""Download and normalize the latest CFTC COT futures reports.

This first implementation deliberately preserves source metadata and raw
category fields. It does not turn positioning into a trading signal.
"""
from __future__ import annotations

import csv
import io
import hashlib
import json
import os
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

YEAR = datetime.now(timezone.utc).year
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "cot-feed.json"

URLS = [
    f"https://www.cftc.gov/files/dea/history/fut_fin_txt_{YEAR}.zip",
    f"https://www.cftc.gov/files/dea/history/fut_disagg_txt_{YEAR}.zip",
]


def download(url: str) -> bytes:
    req = Request(url, headers={"User-Agent": "MacroTerminal/1.0"})
    with urlopen(req, timeout=45) as response:
        return response.read()


def clean(value: str | None):
    if value is None:
        return None
    value = value.strip()
    if value == "":
        return None
    try:
        return float(value.replace(",", ""))
    except ValueError:
        return value


def normalize_row(row: dict[str, str]):
    result = {}
    for key, value in row.items():
        key = re.sub(r"\s+", " ", key.strip().lower())
        result[key] = clean(value)
    return result


def read_zip(payload: bytes):
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        names = [name for name in archive.namelist() if not name.endswith("/")]
        if not names:
            return []
        with archive.open(names[0]) as raw:
            text = io.TextIOWrapper(raw, encoding="utf-8-sig", errors="replace")
            sample = text.read(4096)
            text.seek(0)
            dialect = csv.Sniffer().sniff(sample)
            return [normalize_row(row) for row in csv.DictReader(text, dialect=dialect)]


def serialize_feed(output):
    # Compact JSON preserves every field and row, unlike truncating the history.
    payload = json.dumps(output, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(payload) >= 100 * 1024 * 1024:
        raise ValueError("COT exceeds GitHub 100 MiB limit; retain previous publication and partition history")
    return payload


def partition_reports(reports):
    """Preserve all rows/fields, partition by report and reference month.
    The dashboard's summarized COT is independent of this raw archive.
    """
    manifest=[];parts={}
    for report in reports:
        source=report['source'];name=source.rsplit('/',1)[-1].removesuffix('.zip')
        if not re.fullmatch(r'[A-Za-z0-9_]+',name):raise ValueError('Invalid COT source filename')
        buckets={}
        for row in report['rows']:
            day=str(row.get('report_date_as_yyyy-mm-dd') or '')
            month=day[:7] if re.fullmatch(r'\d{4}-\d{2}-\d{2}',day) else 'unknown'
            buckets.setdefault(month,[]).append(row)
        report_index={'source':source,'rowCount':len(report['rows']),'parts':[]}
        for month,rows in sorted(buckets.items()):
            path=f'cot/{name}/{month}.json'
            payload=serialize_feed({'source':source,'referenceMonth':month,'rows':rows})
            parts[path]=payload
            report_index['parts'].append({'path':path,'rowCount':len(rows),'bytes':len(payload),'sha256':hashlib.sha256(payload).hexdigest()})
        manifest.append(report_index)
    return manifest,parts


def previous_reports():
    if not OUT.exists():return {}
    old=json.loads(OUT.read_text(encoding='utf-8'))
    reports={}
    for report in old.get('reports',[]):
        if isinstance(report.get('rows'),list):reports[report['source']]=report;continue
        rows=[]
        for item in report.get('parts',[]):
            path=(OUT.parent/item['path']).resolve()
            if not path.is_relative_to(OUT.parent.resolve()):raise ValueError('Invalid archive path')
            payload=path.read_bytes()
            if hashlib.sha256(payload).hexdigest()!=item['sha256']:raise ValueError('Archive checksum mismatch')
            rows.extend(json.loads(payload)['rows'])
        reports[report['source']]={'source':report['source'],'rows':rows}
    return reports


def atomic_bytes(path,payload):
    path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_suffix('.json.tmp')
    temporary.write_bytes(payload)
    temporary.replace(path)


def main():
    reports = []
    errors = []
    for url in URLS:
        try:
            rows = read_zip(download(url))
            reports.append({"source": url, "rows": rows})
        except Exception as exc:  # keep the feed valid even if one CFTC file changes
            errors.append({"source": url, "error": str(exc)})

    if not reports:
        raise SystemExit("CFTC download failed; previous feed preserved: " + json.dumps(errors))
    if errors:
        previous=previous_reports()
        for error in errors:
            if error['source'] in previous:reports.append(previous[error['source']])
    manifest,parts=partition_reports(reports)
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    output = {
        "schemaVersion": 2,
        "format": "monthly partitions",
        "source": "CFTC",
        "lastUpdated": now,
        "dataTimestamp": max((str(r.get("report_date_as_yyyy-mm-dd") or "") for report in reports for r in report["rows"]), default="") or None,
        "status": "partial" if errors else "ok",
        "coverage": {"year": YEAR, "reports": len(reports)},
        "delay": "official COT publication delay",
        "method": "CFTC annual compressed text files; fields preserved after normalization",
        "reports": manifest,
        "errors": errors,
    }
    payload=serialize_feed(output)
    for name,part in parts.items():
        path=OUT.parent/name
        if not path.exists() or path.read_bytes()!=part:atomic_bytes(path,part)
    atomic_bytes(OUT,payload)
    print(f"Wrote {OUT} with {len(reports)} report files")


if __name__ == "__main__":
    main()
