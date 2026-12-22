"""CLI entry point:  python -m insta <command>

Local:
  fetch     [--sample] [--raw]                    show matches from Sportlink
  preview   --kind announcement|results [--date D] [--sample] [--photo slot=path]
  whoami                                          check IG token + account id

CI (GitHub Actions):
  draft          --kind announcement|results [--date D] [--sample]
  rerender-issue N                                (label `preview`)
  publish-issue  N                                (label `publish`)
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from datetime import date, datetime
from pathlib import Path

from .config import ROOT, env, load_config
from .posts import default_caption, make_spec, nl_date, photo_slots
from .render import render_post
from .sportlink import (SampleClient, SportlinkClient, recent_results,
                        upcoming_matches)


def _client(sample: bool):
    return SampleClient() if sample else SportlinkClient(env("SPORTLINK_CLIENT_ID"))


def _today(cfg, arg: str | None) -> date:
    return date.fromisoformat(arg) if arg else datetime.now(cfg.tz).date()


def _build_spec(kind: str, cfg, today: date, sample: bool) -> dict:
    client = _client(sample)
    if kind == "announcement":
        matches = upcoming_matches(client, cfg, today)
    else:
        matches = recent_results(client, cfg, today)
    return make_spec(kind, matches, today)


def _title(spec: dict) -> str:
    days = sorted({m["kickoff"][:10] for m in spec["matches"]})
    span = " – ".join(nl_date(date.fromisoformat(d), False) for d in (days[0], days[-1])) \
        if len(days) > 1 else nl_date(date.fromisoformat(days[0]), False)
    prefix = "📣 Aankondiging" if spec["type"] == "announcement" else "📊 Uitslagen"
    return f"{prefix} {span}"


# ---------------- local commands ----------------

def cmd_fetch(a, cfg):
    client = _client(a.sample)
    if a.raw:
        print(json.dumps({"programma": client.programma(cfg.days_ahead),
                          "uitslagen": client.uitslagen(cfg.days_back)},
                         indent=2, ensure_ascii=False))
        return
    today = _today(cfg, a.date)
    for label, ms in (("Upcoming", upcoming_matches(client, cfg, today)),
                      ("Results", recent_results(client, cfg, today))):
        print(f"== {label}")
        for m in ms:
            score = f" {m.home_score}-{m.away_score}" if m.has_result else ""
            print(f"  [{m.team_id}] {m.kickoff:%a %d-%m %H:%M} {m.home} - {m.away}{score}")


def cmd_preview(a, cfg):
    spec = _build_spec(a.kind, cfg, _today(cfg, a.date), a.sample)
    if not spec["matches"]:
        sys.exit("No matches found for this window.")
    for p in a.photo or []:
        slot, path = p.split("=", 1)
        spec["photos"][slot] = str(Path(path).resolve())
    out = Path(a.out) / spec["key"]
    paths = render_post(spec, cfg, out)
    (out / "caption.txt").write_text(default_caption(spec, cfg))
    print(f"Rendered {len(paths)} slide(s) to {out}/")


def cmd_whoami(a, cfg):
    from .instagram import Instagram
    print(json.dumps(Instagram().whoami(), indent=2))


# ---------------- CI commands ----------------

def cmd_draft(a, cfg):
    from .github import LABEL_DRAFT, GitHub, build_body

    gh = GitHub()
    gh.ensure_labels()
    spec = _build_spec(a.kind, cfg, _today(cfg, a.date), a.sample)
    if not spec["matches"]:
        print("No matches in window; no draft created.")
        return
    if (existing := gh.find_draft(spec["key"])):
        print(f"Draft already exists: {existing['html_url']}")
        return
    with tempfile.TemporaryDirectory() as tmp:
        paths = render_post(spec, cfg, Path(tmp))
        urls = [gh.upload_media(p, f"drafts/{spec['key']}/v1/{p.name}") for p in paths]
    body = build_body(spec, default_caption(spec, cfg), urls, photo_slots(spec))
    issue = gh.create_issue(_title(spec), body, [LABEL_DRAFT])
    print(f"Created draft: {issue['html_url']}")


def _rerender_from_issue(gh, cfg, number: int, tmp: Path):
    """Parse issue, download attached photos, re-render, upload. Returns (issue, parsed, urls)."""
    from .github import parse_body

    issue = gh.get_issue(number)
    parsed = parse_body(issue["body"] or "")
    spec = parsed["spec"]
    for slot, url in parsed["photo_urls"].items():
        spec["photos"][slot] = str(gh.download_attachment(url, tmp / "photos", slot))
    paths = render_post(spec, cfg, tmp / "out")
    version = datetime.now().strftime("%Y%m%d-%H%M%S")
    urls = [gh.upload_media(p, f"drafts/{spec['key']}/{version}/{p.name}") for p in paths]
    return issue, parsed, urls


def cmd_rerender_issue(a, cfg):
    from .github import LABEL_PREVIEW, GitHub, set_preview

    gh = GitHub()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            _, _, urls = _rerender_from_issue(gh, cfg, a.number, Path(tmp))
        # Re-fetch right before writing so we don't clobber edits made meanwhile.
        body = gh.get_issue(a.number)["body"]
        gh.update_issue(a.number, body=set_preview(body, urls))
        gh.comment(a.number, "🔄 Preview bijgewerkt met de bijgevoegde foto's.")
    finally:
        gh.remove_label(a.number, LABEL_PREVIEW)


def cmd_publish_issue(a, cfg):
    from .github import LABEL_PUBLISH, LABEL_PUBLISHED, GitHub
    from .instagram import Instagram

    gh = GitHub()
    issue = gh.get_issue(a.number)
    if any(l["name"] == LABEL_PUBLISHED for l in issue["labels"]):
        gh.remove_label(a.number, LABEL_PUBLISH)
        sys.exit("Already published; refusing to post twice.")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            _, parsed, urls = _rerender_from_issue(gh, cfg, a.number, Path(tmp))
        caption = parsed["caption"]
        if "[Schrijf hier" in caption:
            raise SystemExit("Caption still contains the placeholder text; edit it first.")
        result = Instagram().publish(urls, caption)
    except BaseException as e:
        gh.comment(a.number, f"❌ Publiceren mislukt:\n```\n{e}\n```")
        gh.remove_label(a.number, LABEL_PUBLISH)
        raise
    gh.add_labels(a.number, [LABEL_PUBLISHED])
    gh.remove_label(a.number, LABEL_PUBLISH)
    gh.comment(a.number, f"✅ Geplaatst op Instagram: {result.get('permalink') or result['id']}")
    gh.update_issue(a.number, state="closed")
    print(result)


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m insta")
    p.add_argument("--config", default=None)
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name, fn, **kw):
        sp = sub.add_parser(name, **kw)
        sp.set_defaults(fn=fn)
        return sp

    sp = add("fetch", cmd_fetch)
    sp.add_argument("--sample", action="store_true")
    sp.add_argument("--raw", action="store_true")
    sp.add_argument("--date")

    for name, fn in (("preview", cmd_preview), ("draft", cmd_draft)):
        sp = add(name, fn)
        sp.add_argument("--kind", choices=["announcement", "results"], required=True)
        sp.add_argument("--date", help="pretend today is YYYY-MM-DD")
        sp.add_argument("--sample", action="store_true", help="use tests/fixtures data")
        if name == "preview":
            sp.add_argument("--out", default=str(ROOT / "out"))
            sp.add_argument("--photo", action="append", help="slot=path, e.g. heren1=me.jpg")

    for name, fn in (("rerender-issue", cmd_rerender_issue), ("publish-issue", cmd_publish_issue)):
        add(name, fn).add_argument("number", type=int)

    add("whoami", cmd_whoami)

    a = p.parse_args(argv)
    a.fn(a, load_config(a.config))


if __name__ == "__main__":
    main()
