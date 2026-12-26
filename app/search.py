import requests
from app.config import SERPAPI_API_KEY, MAX_SEARCH_RESULTS

def google_search(query: str, num: int | None = None) -> list[dict]:
    if not SERPAPI_API_KEY:
        raise RuntimeError("SERPAPI_API_KEY is missing. Add it to .env.")
    response = requests.get(
        "https://serpapi.com/search.json",
        params={
            "engine": "google",
            "q": query,
            "api_key": SERPAPI_API_KEY,
            "num": min(num or MAX_SEARCH_RESULTS, 20),
            "hl": "en",
            "gl": "in"
        },
        timeout=25
    )
    response.raise_for_status()
    data = response.json()
    return [
        {
            "title": row.get("title", ""),
            "url": row.get("link", ""),
            "snippet": row.get("snippet", ""),
            "source": "Google Search"
        }
        for row in data.get("organic_results", [])
    ]
