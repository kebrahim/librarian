# goodreads-libby-checker

Cross-references your Goodreads "to-read" shelf against your library's Libby
catalog and produces a local HTML report of what's available to borrow right
now.

## Why this exists (and its limits)

Goodreads shut down its public developer API in Dec 2020, and Libby/OverDrive
don't offer a consumer "connect your account" API either. There's no way to
truly *link* the two accounts. What this script does instead:

- Reads a Goodreads CSV export you generate yourself (no scraping, no login).
- Calls the same **unofficial** JSON API (`thunder.api.overdrive.com`) that
  the Libby web app itself uses for search, to check title availability at
  your library. This isn't a documented/stable public API — it could change
  shape without notice. If a run starts returning "not found" for everything,
  see **Troubleshooting** below.

## Setup

No dependencies beyond Python 3.9+ (standard library only).

1. **Export your Goodreads to-read list**: on goodreads.com, go to
   *My Books → Import and export (left sidebar under Tools) → Export Library*.
   Wait for the email/download link, save the CSV somewhere handy.

2. **Find your library's Libby key**: open [libbyapp.com](https://libbyapp.com),
   pick your library, and look at the URL — e.g. `libbyapp.com/library/nypl`
   means the key is `nypl`. This defaults to `nypl` already.

3. Run it:

   ```bash
   python3 check_availability.py path/to/goodreads_library_export.csv
   ```

   Then open `availability.html` in a browser.

## Options

```
--library-key KEY   Libby library key (default: nypl)
--output FILE        Output HTML path (default: availability.html)
--delay SECONDS       Delay between requests, be polite to the API (default: 0.6)
--debug               Print raw API responses, for troubleshooting matches
--shelf SHELF         Goodreads Exclusive Shelf to check (default: to-read)
--format FORMAT       Filter by format ID (e.g. ebook-kindle)
```

## Troubleshooting

If books that you know are in the NYPL catalog show up as "not found":

1. Run with `--debug` on a single-book test CSV and look at the raw JSON
   printed to stderr — check whether `items` is empty or the field names
   (`ownedCopies`, `availableCopies`, etc.) have changed.
2. Open libbyapp.com in a browser, search for that title, and check the
   Network tab (DevTools) for the actual request being made to
   `thunder.api.overdrive.com`. Compare it against `SEARCH_URL` and the
   `params` dict in `search_library()` in `check_availability.py`, and
   adjust as needed.

## Possible next steps

- **Automate the Goodreads export**: replace the manual CSV step with a
  scraper of your public shelf page (no auth needed since to-read shelves are
  public by default), so you don't have to re-export by hand each time.
- **Run on a schedule**: wrap this in a cron job (or a GitHub Action, similar
  to how the ESPN sync in the `mgdream` repo works) and have it email/notify
  you only when something new becomes available, rather than rerunning it
  manually.
