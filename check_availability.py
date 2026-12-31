#!/usr/bin/env python3
"""
Cross-reference a Goodreads shelf export against a library's Libby/OverDrive
catalog and produce an HTML report of what's available to borrow right now.

Usage:
    python3 check_availability.py goodreads_library_export.csv

    Options:
      --library-key KEY   Libby "library key" (default: nypl). Find yours by
                           opening libbyapp.com, choosing your library, and
                           reading the key out of the URL, e.g.
                           libbyapp.com/library/nypl -> key is "nypl".
      --output FILE        Output HTML path (default: availability.html)
      --delay SECONDS       Delay between API calls, be polite (default: 0.6)
      --debug               Print raw JSON for each search so you can see
                             what fields the API is actually returning.
      --format FORMAT       Only include titles with this format ID, e.g. ebook-kindle.
      --shelf SHELF         Goodreads Exclusive Shelf to check (default: to-read).
                             Examples: to-read, currently-reading, read.
                             "want-to-read" is accepted as an alias for "to-read".

This talks to thunder.api.overdrive.com, the same *unofficial* JSON API the
Libby web/app client itself uses for search. It is not a documented public
API and OverDrive can change its shape without notice. If results look wrong
or every book shows as "not found", rerun with --debug on one title, or open
https://libbyapp.com in a browser, search for that title, and check the
Network tab for the real request shape to compare against SEARCH_URL below.
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

SEARCH_URL = "https://thunder.api.overdrive.com/v2/libraries/{library_key}/media"
LIBBY_SEARCH_URL = "https://libbyapp.com/search/{library_key}/query-{query}/page-1"


def clean_isbn(value: str) -> str:
    # Goodreads exports ISBN columns as Excel-formula strings like ="9780123456789".
    return re.sub(r'[="]', "", value or "").strip()


def normalize_shelf(shelf: str) -> str:
    shelf = shelf.strip().lower().replace("_", "-").replace(" ", "-")
    return "to-read" if shelf == "want-to-read" else shelf


def load_to_read(csv_path: str, shelf: str = "to-read") -> list[dict]:
    books = []
    shelf = normalize_shelf(shelf)
    with open(csv_path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            if normalize_shelf(row.get("Exclusive Shelf") or "") != shelf:
                continue
            books.append(
                {
                    "title": (row.get("Title") or "").strip(),
                    "author": (row.get("Author") or "").strip(),
                    "isbn13": clean_isbn(row.get("ISBN13", "")),
                    "isbn": clean_isbn(row.get("ISBN", "")),
                }
            )
    return books


def search_library(library_key: str, query: str, debug: bool = False) -> list[dict]:
    params = {
        "query": query,
        "perPage": 5,
        "page": 1,
        "x-client-id": "dewey",
    }
    url = SEARCH_URL.format(library_key=library_key) + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; goodreads-libby-checker/1.0)",
            "Referer": "https://libbyapp.com/",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if debug:
            body = e.read().decode("utf-8", errors="replace")
            print(f"  [debug] request failed for query={query!r}: HTTP {e.code}\n  [debug] URL: {url}\n  [debug] body: {body}", file=sys.stderr)
        return []
    except Exception as e:
        if debug:
            print(f"  [debug] request failed for query={query!r}: {e}\n  [debug] URL: {url}", file=sys.stderr)
        return []

    if debug:
        print(f"  [debug] query={query!r} -> {json.dumps(data, indent=2)[:2000]}", file=sys.stderr)

    return data.get("items", []) if isinstance(data, dict) else []


def best_match(items: list[dict], book: dict, format_id: str | None = None) -> dict | None:
    if format_id:
        items = [
            item for item in items
            if any(fmt.get("id") == format_id for fmt in item.get("formats", []))
        ]
    if not items:
        return None
    target_isbns = {i for i in (book["isbn13"], book["isbn"]) if i}
    if target_isbns:
        for item in items:
            for fmt in item.get("formats", []):
                if fmt.get("isbn") in target_isbns:
                    return item
    # No ISBN match (or no ISBN to match on) - fall back to the top result,
    # since the query was already title+author scoped.
    return items[0]


def availability_summary(item: dict) -> dict:
    owned = item.get("ownedCopies", 0) or 0
    available = item.get("availableCopies", 0) or 0
    lucky_owned = item.get("luckyDayOwnedCopies", 0) or 0
    lucky_available = item.get("luckyDayAvailableCopies", 0) or 0
    holds = item.get("holdsCount", 0) or 0
    wait_days = item.get("estimatedWaitDays")

    is_available = available > 0 or lucky_available > 0
    return {
        "found": True,
        "title": item.get("title", ""),
        "available_now": is_available,
        "owned_copies": owned,
        "available_copies": available,
        "lucky_day_available": lucky_available > 0,
        "holds_count": holds,
        "estimated_wait_days": wait_days,
    }


def check_book(library_key: str, book: dict, delay: float, debug: bool,
               format_id: str | None = None) -> dict:
    query = f'{book["title"]} {book["author"]}'.strip()
    items = search_library(library_key, query, debug=debug)
    time.sleep(delay)

    match = best_match(items, book, format_id=format_id)
    if match is None:
        return {"found": False, **book}

    summary = availability_summary(match)
    return {**book, **summary}


def render_html(results: list[dict], library_key: str, output_path: str) -> None:
    results = sorted(
        results,
        key=lambda r: (
            0 if r.get("available_now") else 1,
            r.get("estimated_wait_days") if r.get("estimated_wait_days") is not None else 9999,
            r.get("title", ""),
        ),
    )

    rows = []
    for r in results:
        title = html.escape(r.get("title") or "(unknown title)")
        author = html.escape(r.get("author", ""))
        query = urllib.parse.quote(f'{r.get("title", "")} {author}')
        libby_link = LIBBY_SEARCH_URL.format(library_key=library_key, query=query)

        if not r.get("found"):
            status = '<span class="status not-found">not found in catalog</span>'
        elif r.get("available_now"):
            note = "Lucky Day copy" if r.get("lucky_day_available") else f'{r.get("available_copies")} of {r.get("owned_copies")} copies'
            status = f'<span class="status available">available now</span> <span class="detail">({html.escape(str(note))})</span>'
        else:
            wait = r.get("estimated_wait_days")
            wait_txt = f"~{wait} day wait" if wait else f'{r.get("holds_count", 0)} holds, no copies owned' if not r.get("owned_copies") else f'{r.get("holds_count", 0)} holds'
            status = f'<span class="status waitlist">on hold list</span> <span class="detail">({html.escape(str(wait_txt))})</span>'

        rows.append(
            f'<tr><td>{title}</td><td>{author}</td><td>{status}</td>'
            f'<td><a href="{libby_link}" target="_blank" rel="noopener">open in Libby &rarr;</a></td></tr>'
        )

    available_count = sum(1 for r in results if r.get("available_now"))

    page = f"""<!doctype html>
<html>
<head>
<meta charset="utf-8">
<title>Goodreads to-read x Libby availability</title>
<style>
  body {{ font-family: -apple-system, Helvetica, Arial, sans-serif; max-width: 900px; margin: 2rem auto; padding: 0 1rem; color: #1a1a1a; }}
  h1 {{ font-size: 1.4rem; }}
  .summary {{ color: #555; margin-bottom: 1.5rem; }}
  table {{ width: 100%; border-collapse: collapse; }}
  th, td {{ text-align: left; padding: 0.5rem 0.75rem; border-bottom: 1px solid #e5e5e5; vertical-align: top; }}
  th {{ color: #888; font-weight: 600; font-size: 0.85rem; text-transform: uppercase; }}
  .status {{ font-weight: 600; padding: 0.15rem 0.5rem; border-radius: 4px; font-size: 0.85rem; }}
  .available {{ background: #dcfce7; color: #166534; }}
  .waitlist {{ background: #fef3c7; color: #92400e; }}
  .not-found {{ background: #f3f4f6; color: #6b7280; }}
  .detail {{ color: #777; font-size: 0.85rem; }}
  a {{ color: #2563eb; text-decoration: none; }}
  a:hover {{ text-decoration: underline; }}
</style>
</head>
<body>
  <h1>Goodreads to-read list vs. Libby ({html.escape(library_key)})</h1>
  <p class="summary">{available_count} of {len(results)} books currently available to borrow. Generated {time.strftime("%Y-%m-%d %H:%M")}.</p>
  <table>
    <tr><th>Title</th><th>Author</th><th>Status</th><th></th></tr>
    {''.join(rows)}
  </table>
</body>
</html>
"""
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(page)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("csv_path", help="Path to your Goodreads export CSV")
    parser.add_argument("--library-key", default="nypl", help="Libby library key (default: nypl)")
    parser.add_argument("--output", default="availability.html", help="Output HTML file path")
    parser.add_argument("--delay", type=float, default=0.6, help="Seconds to wait between API calls")
    parser.add_argument("--debug", action="store_true", help="Print raw API responses for troubleshooting")
    parser.add_argument("--format", dest="format_id", help="Only include titles with this format ID (e.g. ebook-kindle)")
    parser.add_argument("--shelf", default="to-read", help="Goodreads Exclusive Shelf to check (default: to-read)")
    args = parser.parse_args()

    shelf = normalize_shelf(args.shelf)
    books = load_to_read(args.csv_path, shelf=shelf)
    if not books:
        print(f"No books found on the Goodreads '{shelf}' shelf in that CSV.", file=sys.stderr)
        sys.exit(1)

    format_label = f" ({args.format_id} format only)" if args.format_id else ""
    print(f"Checking {len(books)} books from Goodreads '{shelf}' shelf{format_label} against Libby ({args.library_key})...")
    results = []
    for i, book in enumerate(books, 1):
        print(f"  [{i}/{len(books)}] {book['title']}")
        results.append(check_book(args.library_key, book, args.delay, args.debug, format_id=args.format_id))

    render_html(results, args.library_key, args.output)
    print(f"\nDone. Report written to {args.output}")


if __name__ == "__main__":
    main()
