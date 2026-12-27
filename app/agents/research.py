from app.fetch import Page
from app.schemas import Research, Source
from app.security import looks_injected, untrusted


def _bounded_text(text: str, limit: int = 3500) -> str:
    text = str(text or "")
    return text if len(text) <= limit else text[:limit].rstrip() + "\n[truncated]"


def gather_sources(item: dict, page, searcher, errors: list, fetcher) -> list[dict]:
    sources = []
    if page is not None:
        sources.append({"id": "S1", "url": item.get("url", ""), "kind": "job",
                        "text": _bounded_text(getattr(page, "text", ""))})
    if item.get("company"):
        rows = searcher.search(item["company"] + " engineering blog LLM", num=3)
        for index, row in enumerate(rows, start=2):
            try:
                fetched = fetcher(row["url"])
                sources.append({"id": f"S{index}", "url": row["url"], "kind": "page",
                                "text": _bounded_text(fetched.text)})
            except Exception:
                sources.append({"id": f"S{index}", "url": row["url"], "kind": "snippet",
                                "text": _bounded_text(row.get("snippet", ""), 500)})
    return sources


def ground(findings: list, sources: list[Source]) -> list[dict]:
    source_map = {source.id: source for source in sources}
    out = []
    for finding in findings:
        row = finding.model_dump() if hasattr(finding, "model_dump") else dict(finding)
        source_id = row.get("source_id")
        source = source_map.get(str(source_id)) if source_id is not None else None
        row["source_url"] = source.url if source is not None else ""
        quote = row.get("quote", "")
        if quote:
            if source is not None:
                matching_source = next((candidate for candidate in sources
                                        if quote in candidate.text), None)
                if matching_source is not None:
                    source = matching_source
        if source is None:
            row.update(category="D_insufficient", quote_verified=False)
        elif source.suspicious or looks_injected(source.text):
            row.update(category="D_insufficient", quote_verified=False)
        elif row.get("category") == "B_job_requirement" and source.kind != "job":
            row.update(category="C_inferred", quote_verified=False)
        elif quote and quote not in source.text:
            row.update(category="C_inferred", quote_verified=False)
        else:
            row["quote_verified"] = bool(quote)
        out.append(row)
    return out


def research_company(gateway, item: dict, sources: list[dict]) -> dict:
    models = [Source(**source) for source in sources]
    result = gateway.ask(Research,
        "Use only supplied public evidence. Separate findings into public facts and inferences.",
        untrusted("sources", [s.model_dump() for s in models]) + "\nJob: " + str(item))
    row = result.model_dump()
    row["sources"] = [s.model_dump() for s in models]
    row["findings"] = ground(result.findings, models)
    return row
