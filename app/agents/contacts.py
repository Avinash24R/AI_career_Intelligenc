from app.schemas import ContactList


def find_contacts(gateway, searcher, company: str, errors: list) -> dict:
    rows = searcher.search("site:linkedin.com/in " + company + " engineering manager", num=5)
    if not rows:
        return {"contacts": [], "note": "No verified public profile URLs found; manually research a role profile."}
    result = gateway.ask(ContactList,
        "Extract only publicly listed people and URLs. Never invent a profile.",
        str({"company": company, "results": rows}))
    contacts = [c.model_dump() for c in result.contacts]
    contacts = [c for c in contacts if c.get("url", "").startswith(("https://linkedin.com", "http://linkedin.com", "https://www.linkedin.com", "http://www.linkedin.com"))]
    note = "" if contacts else "No verified public profile URLs found; manually research a role profile."
    return {"contacts": contacts, "note": note}
