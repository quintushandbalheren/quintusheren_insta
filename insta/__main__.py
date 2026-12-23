"""CLI entry point:  python -m insta <command>

Local:
  fetch     [--sample] [--raw]                    show matches from Sportlink
  preview   --kind announcement|results [--date D] [--sample] [--photo slot=path]
  whoami                                          check IG token + account id
  import-canva   [--src assets/canva]             rebuild template backgrounds from Canva SVGs

CI (GitHub Actions):
  draft          --kind announcement|results [--date D] [--sample]
  rerender-issue N                                (label `preview`)
  publish-issue  N                                (label `publish`)
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

import requests

from .config import ROOT, env, load_config
from .posts import default_caption, make_spec, nl_date, photo_slots
from .render import render_post
from .sportlink import (SampleClient, SportlinkClient, recent_results,
                        upcoming_matches)


SAMPLE_TODAY = "2027-01-06"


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
    spec = make_spec(kind, matches, today)
    if sample:  # never collide with (or be mistaken for) a real draft
        spec["key"] = f"sample-{spec['key']}"
    return spec


def _title(spec: dict) -> str:
    days = sorted({m["kickoff"][:10] for m in spec["matches"]})
    span = " – ".join(nl_date(date.fromisoformat(d), False) for d in (days[0], days[-1])) \
        if len(days) > 1 else nl_date(date.fromisoformat(days[0]), False)
    prefix = "📣 Aankondiging" if spec["type"] == "announcement" else "📊 Uitslagen"
    if spec["key"].startswith("sample-"):
        prefix = f"[SAMPLE] {prefix}"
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


def cmd_import_canva(a, cfg):
    from .canva import import_canva
    import_canva(Path(a.src))


def cmd_whoami(a, cfg):
    from .instagram import Instagram
    print(json.dumps(Instagram().whoami(), indent=2))


# ---------------- CI commands ----------------

def report(level: str, title: str, details: str = ""):
    """Print, and in GitHub Actions also show an annotation + job summary on the run page.
    level: notice | warning | error"""
    print(f"{title}\n{details}".strip())
    if not os.environ.get("GITHUB_ACTIONS"):
        return
    msg = title.replace("\n", " ")
    print(f"::{level} title={title.split(':')[0]}::{msg}")
    if (summary := os.environ.get("GITHUB_STEP_SUMMARY")):
        icon = {"notice": "ℹ️", "warning": "⚠️", "error": "❌"}.get(level, "")
        with open(summary, "a") as f:
            f.write(f"### {icon} {title}\n\n{details}\n\n")


def _window(kind: str, cfg, today: date) -> str:
    if kind == "announcement":
        start, end = today, today + timedelta(days=cfg.days_ahead - 1)
    else:
        start, end = today - timedelta(days=cfg.days_back - 1), today
    return f"{nl_date(start)} t/m {nl_date(end)}"


def cmd_draft(a, cfg):
    from .github import LABEL_DRAFT, GitHub, build_body

    gh = GitHub()
    gh.ensure_labels()
    today = _today(cfg, a.date)
    try:
        spec = _build_spec(a.kind, cfg, today, a.sample)
    except requests.RequestException as e:
        report("error", "Sportlink niet bereikbaar, geen draft aangemaakt",
               "Na meerdere pogingen geen antwoord van data.sportlink.com. Waarschijnlijk "
               "een tijdelijke storing: probeer het later opnieuw via *Run workflow*.\n\n"
               f"```\n{type(e).__name__}: {e}\n```")
        sys.exit(1)
    label ="aankondiging" if a.kind == "announcement" else "uitslagen"
    if not spec["matches"]:
        report("notice", f"Geen draft aangemaakt: geen wedstrijden gevonden",
               f"Gezocht naar **{label}** voor {', '.join(t.name for t in cfg.teams)} "
               f"in de periode **{_window(a.kind, cfg, today)}**.")
        return
    if (existing := gh.find_draft(spec["key"])):
        report("notice", "Geen nieuwe draft: deze bestaat al",
               f"[{existing['title']}]({existing['html_url']})")
        return
    with tempfile.TemporaryDirectory() as tmp:
        paths = render_post(spec, cfg, Path(tmp))
        version = datetime.now().strftime("%Y%m%d-%H%M%S")
        urls = [gh.upload_media(p, f"drafts/{spec['key']}/{version}/{p.name}") for p in paths]
    body = build_body(spec, default_caption(spec, cfg), urls, photo_slots(spec))
    issue = gh.create_issue(_title(spec), body, [LABEL_DRAFT])
    sample = " ⚠️ **SAMPLE DATA – niet publiceren!**" if a.sample else ""
    report("notice", f"Draft aangemaakt: {issue['title']}",
           f"👉 [{issue['html_url']}]({issue['html_url']}){sample}\n\n"
           + " ".join(f'<img src="{u}" width="200">' for u in urls))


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
        report("notice", f"Preview bijgewerkt voor issue #{a.number}",
               " ".join(f'<img src="{u}" width="200">' for u in urls))
    finally:
        gh.remove_label(a.number, LABEL_PREVIEW)


def cmd_publish_issue(a, cfg):
    from .github import LABEL_PUBLISH, LABEL_PUBLISHED, GitHub
    from .instagram import Instagram

    gh = GitHub()
    issue = gh.get_issue(a.number)
    if any(l["name"] == LABEL_PUBLISHED for l in issue["labels"]):
        gh.remove_label(a.number, LABEL_PUBLISH)
        report("warning", f"Niet gepubliceerd: issue #{a.number} staat al op Instagram")
        sys.exit(1)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            _, parsed, urls = _rerender_from_issue(gh, cfg, a.number, Path(tmp))
        caption = parsed["caption"]
        if parsed["spec"]["key"].startswith("sample-"):
            raise SystemExit("Dit is een SAMPLE-draft met nepwedstrijden; die wordt nooit gepubliceerd.")
        if "[Schrijf hier" in caption:
            raise SystemExit("De caption bevat nog '[Schrijf hier een kort verslag]'; pas die eerst aan.")
        result = Instagram().publish(urls, caption)
    except BaseException as e:
        gh.comment(a.number, f"❌ Publiceren mislukt:\n```\n{e}\n```")
        gh.remove_label(a.number, LABEL_PUBLISH)
        report("error", f"Publiceren mislukt voor issue #{a.number}", f"```\n{e}\n```")
        raise
    gh.add_labels(a.number, [LABEL_PUBLISHED])
    gh.remove_label(a.number, LABEL_PUBLISH)
    link = result.get("permalink") or result["id"]
    gh.comment(a.number, f"✅ Geplaatst op Instagram: {link}")
    gh.update_issue(a.number, state="closed")
    report("notice", f"Geplaatst op Instagram (issue #{a.number})", link)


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

    sp = add("import-canva", cmd_import_canva,
             help="rebuild assets/templates/*.jpg from Canva SVG exports")
    sp.add_argument("--src", default=str(ROOT / "assets" / "canva"))

    a = p.parse_args(argv)
    # Show urllib3 "Retrying (...)" warnings so slow retries are visible in the log.
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    # The fixtures in tests/fixtures have fixed dates; pick a "today" that makes
    # both the announcement (9-10 Jan) and the results (2-3 Jan) fall in range.
    if getattr(a, "sample", False) and not getattr(a, "date", None):
        a.date = SAMPLE_TODAY
    a.fn(a, load_config(a.config))


if __name__ == "__main__":
    main()
