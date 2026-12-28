# Kairos Chapter Site Template

Website template for Kairos Prison Ministry chapters — currently powering
**Kairos 56** at West Tennessee State Penitentiary ([kairos56.com](https://www.kairos56.com)).

What it provides:

- Public site (home, about, apply, contact) — all wording driven by
  `data/chapter.yaml`, adaptable to any Kairos ministry (men's, women's,
  Kairos Outside, Torch) without code changes
- **Online team application** with e-signature: web form → prefilled official
  PDF → signed electronically via self-hosted [DocuSeal](https://github.com/docusealco/docuseal)
  (print-and-sign fallback included)
- **Team dashboard** (`/members/`) — roster, schedule, announcements —
  protected by a real server-side login
- **No-code content admin** (`/admin/`) via Sveltia CMS
- Admin-changeable team password (`/team-admin/`), no redeploy needed

**Deploying for your chapter:** see [SETUP.md](SETUP.md). Runs on
Cloudflare Pages (free) + one $6/mo server for signing.

**Architecture and design decisions:** see [PLAN.md](PLAN.md).

## Local development

```bash
hugo server          # site only (Functions require `wrangler pages dev`)
```

## Paper application PDF

`static/TeamApplication.pdf` is the official three-page Kairos Inside form with
two chapter-specific areas filled in: the "Return Completed Application to" box
on page 2 and the Team Schedule table on page 3. Regenerate it whenever the
schedule, the event dates, or the leader's contact details change:

```bash
pip install pymupdf pyyaml
python scripts/build_application_pdf.py
```

The script starts from `scripts/TeamApplication-base.pdf` and reads
`data/schedule.yaml` (schedule rows) and `data/chapter.yaml` (event dates,
contact name, email, phone). The rest of the form — including the Statement of
Faith and its signature lines — is left untouched.

For a new chapter or a new leader, also pass the mailing address, which is not
stored in `chapter.yaml`:

```bash
python scripts/build_application_pdf.py --address "123 Main St." "Memphis, TN. 38101"
```

Then upload the same PDF to the DocuSeal template so the online-signing copy
matches the download.

## License

Apache-2.0 (site code). DocuSeal is AGPL-3.0, self-hosted separately.
