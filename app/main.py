import argparse
import json
from datetime import datetime
from pathlib import Path
from app.graph import build_workflow
from app.report import save_outputs
from app.resume import tailor_resume

def main():
    parser = argparse.ArgumentParser(description="AI Career Intelligence Agent")
    parser.add_argument("--query", default="AI Engineer OR LLM Engineer OR Backend Engineer")
    parser.add_argument("--location", default="Ahmedabad, India")
    parser.add_argument("--max-jobs", type=int, default=8)
    parser.add_argument("--profile", default="data/profile.json")
    parser.add_argument("--resume", default=None)
    args = parser.parse_args()

    profile = json.loads(Path(args.profile).read_text(encoding="utf-8"))
    initial_state = {
        "profile": profile,
        "query": args.query,
        "location": args.location,
        "max_jobs": max(1, min(args.max_jobs, 30)),
        "errors": []
    }
    result = build_workflow().invoke(initial_state)
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_dir = f"outputs/{run_id}"
    save_outputs(output_dir, result)

    resume_template = args.resume or profile.get("resume", {}).get("sample_docx_path")
    if resume_template and Path(resume_template).exists() and result.get("analyses"):
        best = max(result["analyses"], key=lambda row: row.get("match", {}).get("fit_score", 0))
        resume_result = tailor_resume(
            resume_template,
            f"{output_dir}/tailored_resume.docx",
            profile,
            best["job"],
            best["match"]
        )
        Path(output_dir, "resume_notes.json").write_text(
            json.dumps(resume_result, indent=2), encoding="utf-8"
        )

    print(f"Completed. Review: {output_dir}")
    print(f"Opportunities analyzed: {len(result.get('analyses', []))}")
    for error in result.get("errors", []):
        print(f"WARNING: {error}")

if __name__ == "__main__":
    main()
