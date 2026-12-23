# Quintus Heren – Instagram automation

Creates weekly Instagram posts for Heren 1, 2 and 3 from Sportlink (HandbalNL) data.

| Post | When (auto) | Format |
|---|---|---|
| Announcement | Wednesday 17:00 | "Next match" slide per match (+ overview first if there are several) |
| Results | Monday 08:00 | Carousel: "Full time" overview + 1 "Full time" slide per team, one shared caption |

## How it works

```
Sportlink API ──► render templates (HTML → JPEG) ──► GitHub issue = draft
                                                          │
               you: edit caption, drop in match photos ◄──┘
                                                          │
               label `preview` → re-render with your photos
               label `publish` → posted to Instagram, issue closed
```

Instagram's API **cannot create drafts** (only publish), so the draft + review
step lives in a GitHub issue.

### Working with a draft issue
1. Open the issue (labelled `insta-draft`) → `···` → **Edit**.
2. Change the text between `<!-- caption:start -->` and `<!-- caption:end -->`.
   For results, replace `[Schrijf hier een kort verslag]` (publishing is
   blocked while that placeholder is still there).
3. Optional: drag a photo between the markers under **Eigen foto's**. It replaces
   the default team photo on that slide. Use JPG/PNG.
4. Add label `preview` to check how it looks (the preview images update).
5. Add label `publish` to post. A comment with the Instagram link appears and the
   issue closes.

## Setup

### 1. Repository
- The repo must be **public**: Instagram downloads images from
  `raw.githubusercontent.com` (rendered images are stored on the `media` branch).
  No secrets are in the code; they live in GitHub Secrets.
- Settings → Actions → General → Workflow permissions: **Read and write**.

### 2. Sportlink
Use the same Club.Dataservice `client_id` as the club website.
Secret: `SPORTLINK_CLIENT_ID`.

**Sportlink blocks GitHub Actions servers**, so in the workflows all Sportlink
traffic goes through a small Cloudflare Worker ([proxy/worker.js](proxy/worker.js)):
1. Free account at <https://dash.cloudflare.com> → *Workers & Pages* → *Create* →
   *Hello World* worker → *Edit code* → paste `proxy/worker.js` → *Deploy*.
2. Generate a key: `openssl rand -hex 32`. Worker → *Settings* → *Variables and
   Secrets* → add **secret** `PROXY_KEY` with that value.
3. GitHub secrets: `SPORTLINK_PROXY_URL` (e.g. `https://sportlink-proxy.<name>.workers.dev`)
   and `SPORTLINK_PROXY_KEY` (same key).
4. Check with Actions → *Diagnose Sportlink connection* (step *Via Cloudflare proxy*
   should show `http=200`).

Locally you don't need the proxy.

Then check the team names in `config.yaml` → `sportlink_names` against the real
data:
```bash
SPORTLINK_CLIENT_ID=xxx python -m insta fetch --raw   # raw JSON
SPORTLINK_CLIENT_ID=xxx python -m insta fetch         # parsed matches
```
If fields such as the score or the venue are missing, adjust the aliases in
`FIELD` in [insta/sportlink.py](insta/sportlink.py).

### 3. Instagram
1. Make the Instagram account a **Professional** profile
   (Settings → *Profile type and tools*).
2. Create a business portfolio (business.facebook.com) and an app at
   <https://developers.facebook.com> with use case *Manage messaging & content on
   Instagram* → *API setup with Unified login*.
3. **Step 1 – Configure your app:** create a configuration with a
   *System-user access token*, expiration *Never*, asset = the Instagram account,
   permissions incl. `instagram_basic` + `instagram_content_publish`.
4. **Step 2 – Generate access tokens:** give the account the *Instagram Tester*
   role (Roles tab, accept the invite in Instagram), then *Generate token*.
   The number under the account name is the `IG_USER_ID`.
5. Check: `IG_ACCESS_TOKEN=... IG_USER_ID=... python -m insta whoami`
6. Secrets: `IG_ACCESS_TOKEN`, `IG_USER_ID`. The token never expires, so there
   is nothing to refresh.

### 4. Team photos & logo
Put them at `assets/teams/heren1.jpg` (etc.) and `assets/club-logo.svg`
(SVG or transparent PNG). Missing files fall back to a neutral background.
Portrait photos (4:5) work best.

## Local development
```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt && playwright install chromium

# render with sample data → out/
python -m insta preview --kind results --sample
python -m insta preview --kind announcement --sample --photo heren1=speler.png

# real data for a given week
python -m insta preview --kind announcement --date 2027-01-06

python -m unittest
```
To test the whole flow in GitHub without real data: Actions → *Create Instagram
drafts* → Run workflow → tick *sample* (leave the date empty).
**Never add `publish` to a sample draft**: it contains fake matches.

## Customising templates
- Colours/fonts: the variables at the top of [templates/base.css](templates/base.css).
- Layouts: `templates/announcement.html`, `results_overview.html`, `result_team.html`
  (Jinja2). Each slide is 1080×1350.
- To use your existing designs as a background, export them as an image, put
  it in `assets/` and use it as `background-image` in the template.
- Captions: `default_caption()` in [insta/posts.py](insta/posts.py).

## Templates
The slides are built on the club's Canva templates:

- `assets/templates/*.jpg` / `*_over.png` – the static parts of each Canva
  template (background, "FULL TIME"/"NEXT MATCH" lettering, sponsor strip),
  below and in front of the photo. Home games use the green version, away
  games the magenta one.
- [templates/](templates/) – HTML that places the dynamic parts on top (photo,
  crests, score, date, venue, league header) at the Canva coordinates.

**Changed something in Canva** (new sponsor, other background)? Download the
designs as SVG (Share → Download → SVG) into `assets/canva/` (git-ignored, it
contains player photos) and run:
```bash
python -m insta import-canva
```
Then check with `python -m insta preview ... --sample` and commit
`assets/templates/`. Which elements count as dynamic is defined per template in
[insta/canva.py](insta/canva.py); only the layout must stay the same.

Photos: the Full time slide uses the team photo (`photo` in `config.yaml`, or
drop one in the draft issue). For Next match a transparent PNG cut-out of a
player gives the Canva look (`player_photo`, or drop it in the issue); a normal
photo also works and fades out at the bottom.
