#!/usr/bin/env python3
"""Sync all presales templates, guides, and curated AI skills from noumi.ai/resources
into README.md, manifest.json, and docs/<stage>.md with accurate authorship and license metadata."""

import argparse
import concurrent.futures
import json
import os
import re
import urllib.request
from datetime import datetime, timezone

UA = "Mozilla/5.0 (compatible; NoumiResourcesSync/2.0; +https://noumi.ai/resources)"

STAGE_ORDER = [
    ("discovery-qualification", "Discovery & qualification", "Account dossiers, stakeholder maps, call prep briefs, and qualification scorecards"),
    ("demo-storytelling", "Demo & prototypes", "Interactive demo interfaces, customer storytelling decks, and prototype scripts"),
    ("poc-pov", "PoC & mutual plans", "PoC success criteria, mutual action plans (MAP), and close-timeline trackers"),
    ("architecture-diagrams", "Architecture & diagrams", "AWS/Azure/GCP diagrams, Draw.io templates, C4 models, and threat-model workflows"),
    ("integration-api-migration", "Integration & migration", "API mapping specs, data migration runbooks, and integration architecture checklists"),
    ("rfp-security-compliance", "RFP, security & compliance", "RFP compliance matrices, bid/no-bid scorecards, DPA reviews, and security evidence maps"),
    ("business-case-roi", "Business case & ROI", "Cloud vs on-prem TCO calculators, CFO approval decks, and enterprise ROI models"),
    ("proposal-sow-handoff", "Proposal, SOW & handoff", "Statements of Work (SOW), implementation kickoff decks, and delivery acceptance criteria"),
    ("competitive-battlecards", "Competitive intelligence", "Buyer-focused battlecards, pricing trackers, and technical competitive profiling"),
    ("presales-ops-qbr", "Presales ops & QBR", "Pipeline risk reviews, SE operating cadences, QBR decks, and account expansion playbooks"),
]

NON_DETAIL_SLUGS = {"templates", "ai-skills"} | {s for s, _, _ in STAGE_ORDER}

FEATURED_SLUGS = [
    "rfp-compliance-matrix-template",
    "cloud-vs-on-prem-tco",
    "aws-architecture-diagrams-in-draw-io",
    "mutual-action-plan-and-close-timeline",
    "software-implementation-kickoff-roadmap-deck",
    "account-research-brief-for-a-first-sales-call",
]


def fetch_text(url, retries=3):
    last_err = None
    for _ in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=25) as r:
                return r.read().decode("utf-8", errors="replace")
        except Exception as e:
            last_err = e
    raise last_err


def extract_author_and_license(node):
    author = ""
    raw_author = node.get("author")
    if isinstance(raw_author, dict):
        author = (raw_author.get("name") or "").strip()
    elif isinstance(raw_author, list) and raw_author:
        first = raw_author[0]
        author = (first.get("name") if isinstance(first, dict) else str(first)).strip()
    elif isinstance(raw_author, str):
        author = raw_author.strip()

    lic = ""
    raw_lic = node.get("license")
    if isinstance(raw_lic, dict):
        lic = (raw_lic.get("name") or raw_lic.get("url") or "").strip()
    elif isinstance(raw_lic, str):
        lic = raw_lic.strip()
    return author, lic


def parse_detail(url):
    slug = url.rstrip("/").split("/")[-1]
    html = fetch_text(url)
    ld_blocks = re.findall(r'<script[^>]+type="application/ld\+json"[^>]*>(.*?)</script>', html, re.S)
    stage_name, stage_slug, title, short_desc, meta_desc = "General", "general", "", "", ""
    author, license_name = "", ""
    for blk in ld_blocks:
        try:
            data = json.loads(blk)
        except Exception:
            continue
        nodes = data.get("@graph", [data]) if isinstance(data, dict) else []
        for node in nodes:
            t = node.get("@type")
            if t == "BreadcrumbList":
                elems = node.get("itemListElement", [])
                if len(elems) >= 2:
                    stage_name = elems[1].get("name", stage_name)
                    iu = elems[1].get("item", "")
                    if "/resources/" in iu:
                        stage_slug = iu.rstrip("/").split("/")[-1]
            elif t in ("SoftwareSourceCode", "DigitalDocument", "CreativeWork", "TechArticle", "Article"):
                if not title:
                    title = node.get("name") or title
                if not short_desc:
                    short_desc = node.get("description") or short_desc
                a, l = extract_author_and_license(node)
                if a and not author:
                    author = a
                if l and not license_name:
                    license_name = l
            elif t == "WebPage":
                if not title:
                    title = node.get("name") or ""
                meta_desc = node.get("description") or meta_desc

    if author == "Noumi" and not license_name:
        license_name = "Free to use and adapt"

    prefix = f"/assets/free-library/{slug}/"
    own_assets = sorted(set(re.findall(re.escape(prefix) + r'[^"\'>\s\\]+', html)))
    skill_md_url = next(("https://noumi.ai" + a for a in own_assets if a.endswith("/SKILL.md")), None)
    cover_url = (
        next(("https://noumi.ai" + a for a in own_assets if a.endswith("cover-800.webp")), None)
        or next(("https://noumi.ai" + a for a in own_assets if a.endswith("cover.webp")), None)
        or next(("https://noumi.ai" + a for a in own_assets if a.endswith("page-1.webp")), None)
    )
    exts = sorted(set(
        os.path.splitext(a)[1].lower().lstrip(".")
        for a in own_assets
        if os.path.splitext(a)[1].lower() in {".xlsx", ".docx", ".pptx", ".pdf", ".drawio", ".md", ".zip"}
    ))
    kind = "skill" if skill_md_url else ("guide" if "guide" in slug or "reference guide" in (title + " " + meta_desc).lower() else "template")
    return {
        "slug": slug,
        "url": url,
        "title": title.strip() or slug.replace("-", " ").title(),
        "description": (short_desc or meta_desc).strip(),
        "kind": kind,
        "stage_slug": stage_slug,
        "stage_name": stage_name,
        "author": author or "See resource page",
        "license": license_name or "See resource page",
        "skill_md_url": skill_md_url,
        "cover_url": cover_url,
        "formats": exts,
    }


def md_escape(s):
    return re.sub(r"\s+", " ", (s or "").replace("|", "\\|")).strip()


def format_badge(item):
    if item.get("skill_md_url"):
        return "`AI Skill`"
    fmts = [f.upper() for f in item.get("formats", []) if f != "zip"]
    if not fmts and "zip" in item.get("formats", []):
        fmts = ["PACK / ZIP"]
    if item.get("kind") == "guide":
        return "`Guide`" + (f" · {'/'.join(fmts)}" if fmts else "")
    return f"`{'/'.join(fmts) if fmts else 'Template'}`"


def build_repo(repo_root, raw_catalog):
    catalog = []
    for x in raw_catalog:
        it = dict(x)
        if it.get("skill_md_url"):
            it["kind"] = "skill"
        elif "guide" in it["slug"] or "reference guide" in (it.get("title", "") + " " + it.get("description", "")).lower():
            it["kind"] = "guide"
        else:
            it["kind"] = "template"
        catalog.append(it)

    total = len(catalog)
    n_skills = sum(1 for x in catalog if x["kind"] == "skill")
    n_templates = total - n_skills
    n_noumi = sum(1 for x in catalog if x.get("author") == "Noumi")
    n_third_party = total - n_noumi

    by_stage = {}
    by_slug = {x["slug"]: x for x in catalog}
    for x in catalog:
        by_stage.setdefault(x["stage_slug"], []).append(x)

    docs_dir = os.path.join(repo_root, "docs")
    os.makedirs(docs_dir, exist_ok=True)

    stage_summary_rows = []
    stage_highlights = []

    for st_slug, st_label, st_blurb in STAGE_ORDER:
        items = sorted(by_stage.get(st_slug, []), key=lambda x: (0 if x["kind"] != "skill" else 1, x["slug"]))
        if not items:
            continue
        sk_cnt = sum(1 for i in items if i["kind"] == "skill")
        tp_cnt = len(items) - sk_cnt
        stage_web = f"https://noumi.ai/resources/{st_slug}?utm_source=github-resources"
        stage_summary_rows.append(
            f"| **[{st_label}](docs/{st_slug}.md)** | {st_blurb} | {tp_cnt} | {sk_cnt} | [Open Gallery →]({stage_web}) |"
        )

        doc_lines = [
            f"# {st_label} — Free Presales Templates & AI Skills ({len(items)} Assets)",
            "",
            f"> {st_blurb}",
            f"> Browse interactive previews & zero-signup downloads: **[noumi.ai/resources/{st_slug}]({stage_web})** · [← Back to All 10 Stages](../README.md)",
            "",
            "| Resource | Type / Format | Author & License | What You Get | Direct Link |",
            "| :--- | :--- | :--- | :--- | :--- |",
        ]
        for it in items:
            desc = md_escape(it["description"])
            if len(desc) > 140:
                desc = desc[:137].rstrip() + "..."
            link = f"https://noumi.ai/resources/{it['slug']}?utm_source=github-resources"
            attrib = f"{md_escape(it['author'])} · `{md_escape(it['license'])}`"
            doc_lines.append(f"| **{md_escape(it['title'])}** | {format_badge(it)} | {attrib} | {desc} | [Preview & Download →]({link}) |")
        doc_lines.append("")
        with open(os.path.join(docs_dir, f"{st_slug}.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(doc_lines))

        picks = items[:4]
        hl = [f"### {st_label} ({len(items)} assets) — [See full list →](docs/{st_slug}.md)", ""]
        for p in picks:
            link = f"https://noumi.ai/resources/{p['slug']}?utm_source=github-resources"
            d = md_escape(p["description"])
            if len(d) > 120:
                d = d[:117].rstrip() + "..."
            hl.append(f"- **[{md_escape(p['title'])}]({link})** ({format_badge(p)}, {md_escape(p['author'])}) — {d}")
        if len(items) > 4:
            hl.append(f"- *[+ {len(items) - 4} more in {st_label} →](docs/{st_slug}.md)*")
        hl.append("")
        stage_highlights.append("\n".join(hl))

    feat_items = [by_slug[s] for s in FEATURED_SLUGS if s in by_slug and by_slug[s].get("cover_url")]
    showcase_html = []
    if len(feat_items) >= 3:
        showcase_html.append("<table>")
        for row_idx in range(0, min(6, len(feat_items)), 3):
            chunk = feat_items[row_idx:row_idx+3]
            showcase_html.append("  <tr>")
            for it in chunk:
                link = f"https://noumi.ai/resources/{it['slug']}?utm_source=github-resources&utm_medium=showcase"
                title_clean = md_escape(it["title"])
                showcase_html.append(
                    f'    <td width="33%" valign="top">'
                    f'<a href="{link}"><img src="{it["cover_url"]}" alt="{title_clean}" width="100%" /></a><br/>'
                    f'<strong><a href="{link}">{title_clean}</a></strong><br/>'
                    f'<sub>{it["stage_name"]} · <a href="{link}">Preview &amp; Download →</a></sub>'
                    f'</td>'
                )
            showcase_html.append("  </tr>")
        showcase_html.append("</table>")

    with open(os.path.join(repo_root, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(
            {
                "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "total": total,
                "skills_count": n_skills,
                "templates_and_guides_count": n_templates,
                "noumi_authored_count": n_noumi,
                "third_party_curated_count": n_third_party,
                "source": "https://noumi.ai/resources",
                "license_note": "MIT license applies to this repository's directory index, scripts, and README only. Each linked resource retains its original authorship and license as listed per item.",
                "items": [
                    {
                        "slug": x["slug"],
                        "title": x["title"],
                        "kind": x["kind"],
                        "stage_slug": x["stage_slug"],
                        "stage_name": x["stage_name"],
                        "author": x["author"],
                        "license": x["license"],
                        "url": f"https://noumi.ai/resources/{x['slug']}?utm_source=github-resources",
                        "cover_url": x.get("cover_url"),
                        "formats": x.get("formats", []),
                    }
                    for x in catalog
                ],
            },
            f,
            ensure_ascii=False,
            indent=2,
        )

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    readme = f"""<p align="center">
  <a href="https://noumi.ai/resources?utm_source=github-resources&utm_medium=banner">
    <img src="assets/banner-presales-resources.png" alt="Noumi Free Presales Templates and AI Skills — 165 Assets Across 10 Deal Stages" width="100%" />
  </a>
</p>

<p align="center">
  <a href="#what-this-repository-is"><strong>Overview</strong></a> ·
  <a href="#presales-scenarios--pain-points-solved"><strong>Scenarios &amp; Pain Points</strong></a> ·
  <a href="#featured-previews-zero-sign-up-download"><strong>Featured Previews</strong></a> ·
  <a href="#all-10-presales-deal-stages-{total}-assets"><strong>All {total} Resources</strong></a> ·
  <a href="https://github.com/noumi-ai/presales-skills"><strong>Curated {n_skills} AI Skills</strong></a> ·
  <a href="https://noumi.ai/resources?utm_source=github-resources"><strong>Web Gallery</strong></a>
</p>

# Free Presales Templates, Workbooks & Curated AI Skills ({total} Resources)

## What This Repository Is

**`noumi-ai/presales-resources`** is an open, structured directory of **{total} free B2B presales assets**—including **{n_templates} editable templates and reference guides** ({n_noumi} authored by Noumi plus curated open-licensed templates in `.xlsx`, `.docx`, `.pptx`, `.drawio`, and PlantUML) and **{n_skills} curated open-source AI Agent Skills (`SKILL.md`)**—organized cleanly across all **10 enterprise deal stages**.

Every item links directly to its visual page preview and zero-signup download page on the [Noumi Free Presales Library](https://noumi.ai/resources?utm_source=github-resources), along with transparent authorship and license attribution in each stage table (`docs/*.md`) and at [noumi.ai/open-source-notices](https://noumi.ai/open-source-notices).

---

## Who This Is Built For

- **Sales Engineers (SEs) & Solution Consultants (SCs)** who need client-ready RFP matrices, PoC plans, Mutual Action Plans (MAPs), and executive decks without starting from blank files.
- **Solutions Architects (SAs)** looking for editable AWS/Azure/GCP architecture templates, C4 models, security review checklists, and integration runbooks.
- **Presales Leaders & RevOps / Proposal Managers** standardizing qualification scorecards, bid/no-bid memos, CFO TCO models, SOW handoffs, and QBR templates across a team.
- **Technical Founders** running enterprise technical sales cycles without a dedicated proposal team.

---

## Presales Scenarios & Pain Points Solved

| Common Presales Bottleneck | Deal Stage | Ready-to-Use Free Resources |
| :--- | :--- | :--- |
| **Gated vendor templates** force you to hand over a corporate email and take cold sales calls just to see a basic spreadsheet | Every Stage | All {total} templates &amp; skills are **100% ungated**—inspect page previews and download native editable files immediately |
| **Blank-page paralysis on RFPs &amp; RFIs** leads to missed compliance clauses and inconsistent team scoring | [RFP, Security &amp; Compliance](docs/rfp-security-compliance.md) | [RFP Compliance Matrix (XLSX)](https://noumi.ai/resources/rfp-compliance-matrix-template?utm_source=github-resources), [Bid/No-Bid Scorecard (DOCX)](https://noumi.ai/resources/rfp-bid-no-bid?utm_source=github-resources), [RFI Clarification Log (XLSX)](https://noumi.ai/resources/rfi-response-workbook-and-clarification-log?utm_source=github-resources) |
| **Inconsistent cloud &amp; security diagrams** slow down technical architecture reviews and security sign-off | [Architecture &amp; Diagrams](docs/architecture-diagrams.md) | [AWS Draw.io Diagrams](https://noumi.ai/resources/aws-architecture-diagrams-in-draw-io?utm_source=github-resources), [C4 PlantUML Templates](https://noumi.ai/resources/c4-architecture-diagram-templates-for-plantuml?utm_source=github-resources), [Azure Landing Zone Checklist](https://noumi.ai/resources/azure-landing-zone-architecture-review-checklist?utm_source=github-resources) |
| **PoCs drag on without exit criteria** and champions struggle to justify budget to the CFO | [PoC &amp; Mutual Plans](docs/poc-pov.md) · [Business Case &amp; ROI](docs/business-case-roi.md) | [PoC Success Criteria (DOCX)](https://noumi.ai/resources/poc-success-criteria?utm_source=github-resources), [Mutual Action Plan Tracker (XLSX)](https://noumi.ai/resources/mutual-action-plan-and-close-timeline?utm_source=github-resources), [Cloud vs. On-Prem TCO Model (XLSX)](https://noumi.ai/resources/cloud-vs-on-prem-tco?utm_source=github-resources) |
| **Rocky sales-to-delivery handoffs** cause post-sale surprises and scope disputes | [Proposal, SOW &amp; Handoff](docs/proposal-sow-handoff.md) | [Software Implementation SOW (DOCX)](https://noumi.ai/resources/software-implementation-statement-of-work?utm_source=github-resources), [Kickoff Roadmap Deck (PPTX)](https://noumi.ai/resources/software-implementation-kickoff-roadmap-deck?utm_source=github-resources), [Deliverable Acceptance Criteria (DOCX)](https://noumi.ai/resources/deliverable-expectations-and-acceptance-criteria?utm_source=github-resources) |

---

## Featured Previews (Zero Sign-Up Download)

{chr(10).join(showcase_html)}

---

## All 10 Presales Deal Stages ({total} Assets)

| Stage | What It Covers | Templates &amp; Guides | AI Skills | Full Stage List / Web Gallery |
| :--- | :--- | :---: | :---: | :--- |
{chr(10).join(stage_summary_rows)}

---

## Highlights Across Every Stage

{chr(10).join(stage_highlights)}

---

## Licensing & Attribution

- **Repository Index &amp; Scripts**: This repository's Markdown index, `manifest.json`, and sync script are licensed by Noumi under [MIT](LICENSE).
- **Noumi-Authored Templates ({n_noumi} assets)**: Free to download, use, and adapt for internal and client presales work.
- **Curated Third-Party Resources ({n_third_party} assets)**: Redistributed/linked under their respective original open-source or open-content licenses (`Apache-2.0`, `MIT`, `CC BY 4.0`, `ISC`, etc.). See each stage table in `docs/*.md`, [`noumi-ai/presales-skills/THIRD_PARTY_NOTICES.md`](https://github.com/noumi-ai/presales-skills/blob/main/THIRD_PARTY_NOTICES.md), and [noumi.ai/open-source-notices](https://noumi.ai/open-source-notices).

---

*Auto-synced daily from [`noumi.ai/resources`](https://noumi.ai/resources?utm_source=github-resources) (last synced: `{today}`) · Repo index licensed under [MIT](LICENSE); linked assets retain their respective original licenses.*
"""
    with open(os.path.join(repo_root, "README.md"), "w", encoding="utf-8") as f:
        f.write(readme)

    print(f"Built presales-resources: {total} items ({n_noumi} Noumi + {n_third_party} curated third-party) across 10 docs/")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from-cache", help="Path to cached catalog.json")
    ap.add_argument("--repo-root", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    args = ap.parse_args()

    if args.from_cache and os.path.exists(args.from_cache):
        catalog = json.load(open(args.from_cache, encoding="utf-8"))
    else:
        sm = fetch_text("https://noumi.ai/sitemap.xml")
        urls = sorted(set(u for u in re.findall(r"<loc>(.*?)</loc>", sm) if "/resources/" in u))
        detail_urls = [u for u in urls if u.rstrip("/").split("/")[-1] not in NON_DETAIL_SLUGS]
        catalog = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as ex:
            for item in ex.map(parse_detail, detail_urls):
                catalog.append(item)

    build_repo(args.repo_root, catalog)


if __name__ == "__main__":
    main()
