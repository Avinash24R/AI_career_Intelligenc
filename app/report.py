import json
from pathlib import Path


def save_outputs(output_dir: str, state: dict):
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.json").write_text(
        json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    lines = [
        "# AI Career Intelligence — Outreach Drafts",
        "",
        "> Drafts only. Verify vacancy status, sources, recipient, and resume before sending.",
        "",
    ]
    for item in state.get("analyses", []):
        job = item.get("job", {})
        outreach = item.get("outreach", {})
        lines.extend(
            [
                f"## {job.get('title', 'Role')} — {job.get('company', 'Company')}",
                f"Job link: {job.get('url', 'Not available')}",
                "",
                "### Company email",
                outreach.get("outreach_email", "Not generated"),
                "",
                "### LinkedIn connection note",
                outreach.get("linkedin_connection_note", "Not generated"),
                "",
                "### LinkedIn follow-up",
                outreach.get("linkedin_followup_message", "Not generated"),
                "",
                "---",
                "",
            ]
        )
    (out / "outreach.md").write_text("\n".join(lines), encoding="utf-8")
