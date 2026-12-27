"""Command line interface. See `python -m app.main --help`."""
import argparse
import json
import os
import shlex
import sqlite3
import subprocess  # nosec B404 - only used to open the user's own editor
import sys
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import cast

from langchain_core.runnables.config import RunnableConfig  # pyright: ignore[reportMissingImports]
from langgraph.checkpoint.sqlite import SqliteSaver  # pyright: ignore[reportMissingImports]

from app import review
from app.agents.candidate import load_profile
from app.agents.resume import tailor_resume
from app.config import ConfigError, Settings
from app.gateway import BudgetExhausted, Gateway, GatewayError
from app.graph import Deps, State, build_workflow
from app.obs import setup_logging
from app.schemas import Model
from app.search import Searcher
from app.store import Store


class Ping(Model):
    ok: bool


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog="career", description="Career intelligence agents (drafts only)")
    sub = top.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="discover, research, match and draft")
    run.add_argument("--location", default="India")
    run.add_argument("--max-jobs", type=int, default=5)
    run.add_argument("--max-companies", type=int, default=3)
    run.add_argument("--profile", default="data/profile.json")
    run.add_argument("--resume-template", default=None)
    run.add_argument("--resumes", type=int, default=2, help="tailor resumes for the top N vacancies")
    run.add_argument("--run-id", help="resume an interrupted run")
    run.add_argument("--new-only", action="store_true", help="skip companies already analysed recently")
    sub.add_parser("doctor", help="check the gateway connection")
    sub.add_parser("list", help="show drafts and their approval status")
    for name in ("show", "approve", "reject", "edit", "export"):
        cmd = sub.add_parser(name)
        cmd.add_argument("run_id")
        cmd.add_argument("company")
        if name == "edit":
            cmd.add_argument("file", choices=[n for n in review.DRAFTS if not n.endswith(".docx")])
    return top


def run(args, settings: Settings) -> int:
    settings.require_keys()
    profile = load_profile(args.profile)
    run_id = args.run_id or datetime.now().strftime("%Y%m%d_%H%M%S")
    root = settings.data_dir / "outputs"
    review.safe_folder(root, run_id)  # validates a user-supplied id
    store = Store(settings.data_dir, settings.cache_ttl_hours)
    gateway = Gateway(settings, store, run_id=run_id)
    deps = Deps(gateway, Searcher(settings, store), profile, new_only=args.new_only)
    config = cast(RunnableConfig, {"configurable": {"thread_id": run_id}, "max_concurrency": settings.llm_concurrency,
              "recursion_limit": 10})
    print(f"Run id: {run_id}", flush=True)
    started = time.monotonic()
    with closing(sqlite3.connect(settings.data_dir / "checkpoints.db", check_same_thread=False)) as db:
        app = build_workflow(deps, SqliteSaver(db))
        pending = app.get_state(config)
        inputs = None if args.run_id and pending.values else {
            "location": args.location[:80], "max_jobs": max(0, min(args.max_jobs, 25)),
            "max_companies": max(0, min(args.max_companies, 25)), "results": [], "errors": []}
        try:
            typed_inputs = cast(State, inputs) if inputs is not None else None
            state = app.invoke(typed_inputs, config)
        except BudgetExhausted as exc:
            print(f"Stopped: {exc}\nResume later: python -m app.main run --run-id {run_id}", file=sys.stderr)
            return 3
    results, errors = state.get("results", []), list(state.get("errors", []))
    folder = review.save_run(root, run_id, results, errors, gateway.usage)

    template = args.resume_template or profile.get("resume", {}).get("sample_docx_path")
    if template and Path(template).is_file():
        vacancies = sorted((r for r in results if r["item"].get("title") and r.get("pitch")),
                           key=lambda r: r["match"]["score"], reverse=True)[:max(0, args.resumes)]
        for row in vacancies:
            target = folder / review.slugify(row["item"]["company"], row["item"]["url"])
            try:
                notes = tailor_resume(gateway, template, target / "resume.docx", profile,
                                      row["item"], row["match"])
                review.write_private(target / "resume_changes.json", json.dumps(notes, indent=2))
            except (GatewayError, ValueError) as exc:
                print(f"WARNING: resume for {row['item']['company']}: {exc}", file=sys.stderr)
    else:
        print("No resume template found: resume tailoring skipped.", file=sys.stderr)

    print(f"Report: {folder / 'report.md'}")
    print(f"Companies analysed: {len(results)}, warnings: {len(errors)}, "
          f"seconds: {time.monotonic() - started:.0f}, usage: {gateway.usage}")
    return 0 if results or not errors else 1


def main(argv=None) -> int:
    args = parser().parse_args(argv)
    setup_logging(os.getenv("LOG_LEVEL", "INFO"))
    os.umask(0o077)
    try:
        settings = Settings.from_env()
        root = settings.data_dir / "outputs"
        if args.command == "run":
            return run(args, settings)
        if args.command == "doctor":
            if not settings.gateway_key or settings.gateway_key == "replace_me":
                raise ConfigError("Set GATEWAY_API_KEY in .env")
            gateway = Gateway(settings, Store(settings.data_dir))
            for tier in ("fast", "strong"):
                gateway.ask(Ping, "Health check.", 'Return {"ok": true}.', tier=tier, private=True)
                print(f"{tier} model OK through {settings.gateway_url}")
            print("SEARCHAPI_API_KEY is " + ("set" if settings.serpapi_key else "MISSING"))
            return 0
        if args.command == "list":
            for folder in sorted(root.glob("*/*/match.json")):
                company = folder.parent
                print(f"{company.parent.name}  {company.name:45}  {review.status(company)}")
            return 0
        folder = review.safe_folder(root, args.run_id, args.company)
        if not folder.is_dir():
            raise review.ReviewError("no such company folder")
        if args.command == "show":
            for name in review.DRAFTS:
                if (folder / name).is_file() and not name.endswith(".docx"):
                    print(f"----- {name}\n{(folder / name).read_text(encoding='utf-8')}")
            print(f"Status: {review.status(folder)}\nFiles: {folder}")
        elif args.command == "edit":
            editor = shlex.split(os.getenv("EDITOR", "nano"))
            subprocess.run([*editor, str(folder / args.file)], check=False)  # nosec B603
        elif args.command in ("approve", "reject"):
            review.decide(folder, "approved" if args.command == "approve" else "rejected")
            print(review.status(folder))
        else:
            destination = settings.data_dir / "approved"
            print(f"Exported {review.export(folder, destination)} to {destination}. Send them yourself.")
        return 0
    except (ConfigError, GatewayError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
