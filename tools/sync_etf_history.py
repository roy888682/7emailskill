#!/usr/bin/env python3
"""Import actual report artifacts, persist daily observations, rebuild static data."""
import argparse
import io
import json
import os
import sys
import time
import urllib.error
import urllib.request
import urllib.parse
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.etf_history import KST, build_site_data, save_snapshot, snapshot_from_audit

ROOT = Path(__file__).resolve().parents[1]
REPO = "roy888682/7emailskill"


class ArtifactRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, url):
        redirected = super().redirect_request(request, fp, code, message, headers, url)
        if redirected is not None and urllib.parse.urlparse(request.full_url).netloc != urllib.parse.urlparse(url).netloc:
            redirected.remove_header("Authorization")
        return redirected


def github_get(path, binary=False):
    if not path.startswith(f"https://api.github.com/repos/{REPO}/"):
        raise ValueError("Only this repository's Actions API is allowed")
    request = urllib.request.Request(path, headers={
        "Accept": "application/vnd.github+json", "User-Agent": "7emailskill-etf-history",
        "Authorization": "Bearer " + os.environ["GITHUB_TOKEN"], "X-GitHub-Api-Version": "2022-11-28"})
    for attempt in range(3):
        try:
            with urllib.request.build_opener(ArtifactRedirectHandler()).open(request, timeout=60) as response:
                raw = response.read()
            return raw if binary else json.loads(raw)
        except (urllib.error.URLError, TimeoutError):
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def _korean_time(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(KST)


def saved_collections(history):
    """{collection date: (run id, collection time)} for every day already kept in Git."""
    saved = {}
    for path in sorted(Path(history).glob("????-??-??.json")):
        snapshot = json.loads(path.read_text(encoding="utf-8"))
        saved[snapshot["date"]] = (snapshot["source"].get("run_id"), _korean_time(snapshot["collected_at"]))
    return saved


def already_saved(run, saved):
    """Whether downloading this run again could not change any saved day."""
    started, finished = _korean_time(run["run_started_at"]), _korean_time(run["updated_at"])
    # A repeated attempt keeps its run id, so only a collection made after its start counts.
    if any(run_id == run["id"] and collected >= started for run_id, collected in saved.values()):
        return True
    same_day = saved.get(started.date().isoformat())
    return started.date() == finished.date() and same_day is not None and same_day[1] >= finished


def report_running(runs, now=None):
    """Whether a mail run is collecting now. Its end starts this workflow again, so a second
    collection of every ETF at the same time would only slow both down. A run that has been
    waiting for hours is not relied on."""
    now = now or datetime.now(KST)
    return any(run["head_branch"] == "main" and run["status"] != "completed"
               and now - _korean_time(run["run_started_at"]) < timedelta(hours=6) for run in runs)


def import_github(history):
    """Read only main-branch production mail runs; never import test fixtures.

    Returns whether another mail run is collecting right now.
    """
    base = f"https://api.github.com/repos/{REPO}/actions"
    runs = github_get(base + "/workflows/daily_ath_email.yml/runs?branch=main&per_page=30")["workflow_runs"]
    saved, imported, known = saved_collections(history), 0, 0
    for run in reversed(runs):
        if (run["head_branch"] != "main" or run["status"] != "completed"
                or run.get("path") != ".github/workflows/daily_ath_email.yml"):
            continue
        if already_saved(run, saved):
            known += 1
            continue
        artifacts = [artifact for artifact in github_get(base + f"/runs/{run['id']}/artifacts?per_page=100")["artifacts"]
                     if not artifact["expired"]]
        # The audit carries the whole mail and its screenshots. It is needed only when a
        # failed run left no small observation export behind.
        exports = [artifact for artifact in artifacts if artifact["name"].startswith("etf-observation-")]
        audits = [artifact for artifact in artifacts if artifact["name"].startswith("email-delivery-diagnostics-")]
        for artifact in exports or audits:
            source = {"kind": "report_export" if exports else "recovered_report_audit",
                      "run_id": run["id"], "commit": run["head_sha"], "url": run["html_url"]}
            with zipfile.ZipFile(io.BytesIO(github_get(artifact["archive_download_url"], binary=True))) as archive:
                files = {Path(name).name: name for name in archive.namelist()}
                if exports and "etf-tracker-snapshot.json" in files:
                    snapshot = {**json.loads(archive.read(files["etf-tracker-snapshot.json"])), "source": source}
                elif not exports and all(name in files for name in
                                         ("market-date-proof.json", "email-body.html", "report-manifest.json")):
                    try:
                        snapshot = snapshot_from_audit(
                            archive.read(files["market-date-proof.json"]), archive.read(files["email-body.html"]),
                            archive.read(files["report-manifest.json"]), run["run_started_at"], source)
                    except (ValueError, KeyError, OverflowError) as error:
                        print(f"Skip incompatible historical audit {run['id']}: {error}")
                        continue
                else:
                    continue
            imported += int(save_snapshot(snapshot, history))
    print(f"Imported/updated {imported} actual daily report observations; {known} runs were already saved")
    return report_running(runs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path)
    parser.add_argument("--github", action="store_true")
    parser.add_argument("--build-only", action="store_true")
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    history = args.root / "data" / "etf-history"
    running = import_github(history) if args.github else False
    if args.snapshot:
        save_snapshot(json.loads(args.snapshot.read_text(encoding="utf-8")), history)
    index = build_site_data(history, args.root / "dashboard" / "data")
    today = datetime.now(KST).date().isoformat()
    missing = not index["dates"] or index["dates"][-1] != today
    if missing and running:
        print("A mail report is being prepared; its observations are imported as soon as it finishes")
    need = missing and not running
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            output.write(f"need_collection={str(need).lower()}\n")
    print(json.dumps({"days": len(index["dates"]), "etfs": len(index["columns"]["id"]),
                      "latest_collection": index["updated_at"], "need_collection": need}, ensure_ascii=False))


if __name__ == "__main__":
    main()
