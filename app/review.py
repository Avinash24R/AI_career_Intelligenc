"""Human-in-the-loop: every output is an editable file; approval is recorded
with a hash, so any later edit cancels it. Nothing here can send anything."""
import hashlib
import json
import os
import re
import shutil
import time
from pathlib import Path

from app.security import md_safe

DRAFTS = ("email.txt", "linkedin_note.txt", "linkedin_followup.txt", "resume.docx",
          "job.json", "research.json", "match.json")
_SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,60}")


class ReviewError(ValueError):
    pass


def slugify(company: str, url: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", company.lower()).strip("-")[:40] or "company"
    return f"{base}-{hashlib.sha256(url.encode()).hexdigest()[:6]}"


def safe_folder(root: Path, run_id: str, slug: str = "") -> Path:
    """Blocks path traversal through run ids and company slugs."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", run_id) or (slug and not _SLUG.fullmatch(slug)):
        raise ReviewError("invalid run id or company id")
    folder = (root / run_id / slug).resolve()
    if not folder.is_relative_to(root.resolve()):
        raise ReviewError("path escapes the output folder")
    return folder


def write_private(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.write_text(text, encoding="utf-8")
    os.chmod(path, 0o600)


def _link(url: str) -> str:
    return "<" + url.replace(">", "%3E").replace("<", "%3C").replace("\n", "") + ">"


def company_profile(row: dict) -> str:
    """The company folder's main document. Public facts and guesses are kept apart."""
    item, research, match = row["item"], row["research"], row["match"]
    out = [f"# {md_safe(item['company'])}", "",
           "> Built from public pages only. Guesses are labelled. Open the sources before you rely on them.", "",
           "## What they do", md_safe(research.get("company_summary") or "Not found in the sources."), ""]
    if research.get("offerings"):
        out += [f"- {md_safe(o)}" for o in research["offerings"]] + [""]
    if research.get("stack"):
        out += [f"Technology mentioned: {md_safe(', '.join(research['stack']))}", ""]
    out += ["## Current projects and products"]
    out += [f"- **{md_safe(p['name'])}**: {md_safe(p['summary'])} {_link(p['source_url'])}"
            for p in research.get("projects", [])] or ["- None described in the sources."]
    out += ["", "Public pages may be old: confirm in conversation that these are still active."]

    findings = research.get("findings", [])
    stated = [f for f in findings if f["category"] in ("A_public_challenge", "B_job_requirement")
              and f["quote_verified"]]
    guessed = [f for f in findings if f not in stated and f["category"] != "D_insufficient"]
    out += ["", "## Possible challenges", "", "### Stated publicly (quote checked against the source)"]
    out += [f"- {md_safe(f['claim'])} {_link(f['source_url'])}" for f in stated] or ["- None found."]
    out += ["", "### My guesses (not confirmed by the company)"]
    out += [f"- {md_safe(f['claim'])} [{md_safe(f['topic'])}]" for f in guessed] or ["- None."]

    out += ["", "## Openings"]
    if item.get("title"):
        out.append(f"- **{md_safe(item['title'])}** ({md_safe(item.get('availability', 'unverified'))}) "
                   f"{_link(item['url'])}")
    out += [f"- {md_safe(o['title'])}, {md_safe(o['location'])} {md_safe(o.get('posted', ''))} {_link(o['url'])}"
            for o in row.get("openings", []) if o["url"] != item.get("url")]
    if not item.get("title") and not row.get("openings"):
        out.append("- No opening found on Google Jobs. Check their careers page before saying there is none.")

    out += ["", "## Where my work could help", f"Fit score: {match['score']}/100 ({row['strategy']['priority']})", ""]
    out += [f"- **{md_safe(m['project'])}** ({md_safe(', '.join(m['features']))}): "
            f"{md_safe(m['value_to_demonstrate'])}" for m in match["matches"]] or ["- No clear match."]
    out += ["", f"Skills I am missing: {md_safe(', '.join(match['missing_skills']) or 'none listed')}"]
    if research.get("missing_information"):
        out += ["", "## Not known", *[f"- {md_safe(m)}" for m in research["missing_information"]]]
    out += ["", "## Sources", *[f"- {md_safe(s['title'] or s['kind'])} {_link(s['url'])}"
                               for s in research.get("sources", [])]]
    return "\n".join(out) + "\n"


def save_run(root: Path, run_id: str, results: list[dict], errors: list, usage: dict) -> Path:
    folder = safe_folder(root, run_id)
    ranked = sorted(results, key=lambda r: r["match"]["score"], reverse=True)
    lines = ["# Opportunity report", "",
             "> Drafts only. Open each source and vacancy before acting. Nothing has been sent.", ""]
    for row in ranked:
        item, match, research = row["item"], row["match"], row["research"]
        slug = slugify(item["company"], item["url"])
        target = safe_folder(root, run_id, slug)
        for name, data in (("job.json", item), ("research.json", research), ("match.json", match)):
            write_private(target / name, json.dumps(data, indent=2, ensure_ascii=False))
        write_private(target / "company_profile.md", company_profile(row))
        if pitch := row.get("pitch"):
            write_private(target / "email.txt", f"Subject: {pitch['subject']}\n\n{pitch['email']}\n")
            write_private(target / "linkedin_note.txt", pitch["linkedin_note"] + "\n")
            write_private(target / "linkedin_followup.txt", pitch["linkedin_followup"] + "\n")
        lines += [f"## {md_safe(item['company'])}: {match['score']}/100, {row['strategy']['priority']}",
                  f"Folder: `{slug}`",
                  f"Role: {md_safe(item.get('title') or 'no vacancy found')} ({item.get('availability')})",
                  f"Link: <{item['url'].replace('>', '%3E')}>",
                  f"Builds: {md_safe(match['company_builds'])}",
                  f"Appears to need: {md_safe(match['team_appears_to_need'])}",
                  "Score: " + ", ".join(f"{k} {v}" for k, v in match["breakdown"].items())]
        if match["score_caps"]:
            lines.append("Score capped: " + "; ".join(match["score_caps"]))
        lines.append("Evidence:")
        for f in research["findings"]:
            tag = f["category"] + ("" if f["quote_verified"] else ", quote NOT verified")
            url = f["source_url"].replace(">", "%3E")
            lines.append(f"- [{tag}] {md_safe(f['claim'])} (<{url}>)")
        if not research["findings"]:
            lines.append("- none")
        lines += [f"Project: {md_safe(m['project'])} ({md_safe(', '.join(m['features']))})"
                  for m in match["matches"]]
        lines.append(f"Missing skills: {md_safe(', '.join(match['missing_skills']) or 'none listed')}")
        people = row.get("contacts", {})
        lines += [f"Contact: {md_safe(p['name'])}, {md_safe(p['position'])} <{p['url']}>"
                  for p in people.get("contacts", [])]
        if people.get("note"):
            lines.append(md_safe(people["note"]))
        lines += [f"**Check:** {md_safe(w)}" for w in row.get("pitch", {}).get("warnings", [])]
        lines += [f"Next: {row['strategy']['next_action']}", ""]
    lines += ["## Run", f"Errors: {len(errors)}"] + [f"- {md_safe(e)}" for e in errors]
    lines.append(f"Model usage: {json.dumps(usage)}")
    write_private(folder / "report.md", "\n\n".join(lines).replace("\n\n- ", "\n- ") + "\n")
    return folder


def _hashes(folder: Path) -> dict:
    return {n: hashlib.sha256((folder / n).read_bytes()).hexdigest() for n in DRAFTS if (folder / n).is_file()}


def status(folder: Path) -> str:
    record = folder / "approval.json"
    if not record.is_file():
        return "draft"
    data = json.loads(record.read_text())
    if data["decision"] != "approved":
        return data["decision"]
    return "approved" if data["files"] == _hashes(folder) else "edited after approval"


def decide(folder: Path, decision: str) -> None:
    if not (folder / "match.json").is_file():
        raise ReviewError("no such company folder")
    write_private(folder / "approval.json",
                  json.dumps({"decision": decision, "at": time.time(), "files": _hashes(folder)}, indent=2))


def export(folder: Path, destination: Path) -> list[str]:
    """The only way drafts leave the workspace, and only when approved."""
    if status(folder) != "approved":
        raise ReviewError(f"not exportable: status is '{status(folder)}'")
    destination.mkdir(parents=True, exist_ok=True, mode=0o700)
    names = [n for n in DRAFTS if not n.endswith(".json") and (folder / n).is_file()]
    for name in names:
        shutil.copyfile(folder / name, destination / f"{folder.name}-{name}")
    return names
