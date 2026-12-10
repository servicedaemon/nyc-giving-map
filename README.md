# NYC Giving Map

A map of ways to give back in New York City over the coming days: volunteer
shifts, fundraisers, drives, and the groups that take donations year-round.
See it at [artofservice.nyc/giving-map](https://artofservice.nyc/giving-map/).

## Where the listings come from

- Event calendars crawled by [Loitering NYC](https://loiteringnyc.jaan.io/map),
  by Jaan Altosaar, used with his permission. His data is not in this repository.
- [NYC Fun Events](https://nycfunevents.com/)' public event file, whose terms
  welcome reuse with a link back to each event. Only events whose words suggest a
  way to give are read. Its file is not in this repository either.
- Newsletters from local groups, sent to the map's inbox. Only the senders in
  `registry/newsletters.toml` are read.
- Entries people send in through the map.
- Lists kept by hand in `registry/`: groups that take donations, weekly
  volunteer shifts, and venue addresses a person confirmed.

## How a listing gets on the map

Claude Haiku screens each new listing once. Claude Sonnet decides the ones that
might be a way to give: what kind it is, when and where, with a quote from the
source for each. A listing goes up only if those quotes are in the source, its
place is in New York City and its link works. Nothing is ranked or rated. A
visitor's report hides a listing at once, until a person looks at it.

## Running it

It needs [uv](https://docs.astral.sh/uv/) for the Python side and Node 24 for
the page's tests and the local site.

A fresh clone won't show a map yet. The map tiles, the listings the page reads
(`site/data/listings.json`) and Loitering NYC's event file are not in the
repository, and sorting the listings needs an Anthropic API key. The tests run
without any of them.

```bash
uv run python -m givingmap daily             # the morning's job: build, publish to the site, write out/health.md
uv run python -m givingmap run --budget 10   # read, sort, place and write the data files (no publish)
uv run python -m givingmap run --offline     # rebuild from cached AI decisions, with no network and no AI calls
uv run python -m givingmap restore <id>      # bring back a listing a visitor's report hid
uv run python -m givingmap suggest-venues    # where are the venues nothing could place? (for a person to confirm)
uv run python -m givingmap visitors          # the map's visitor counts
uv run pytest -q                             # Python tests
npm test                                     # page and function tests
npx netlify dev                              # the site and its functions on this computer
```

Settings live in `.env`, which git ignores: `ANTHROPIC_API_KEY`;
`PUBLISH_SECRET` and `MAP_SITE_URL`, for publishing to the site;
`LOITERING_REPO`, Loitering NYC's data repository, if it has been shared with
you; `GMAIL_USER` and `GMAIL_APP_PASSWORD`, for the newsletter inbox.

The map tiles are not in the repository (about 96 MB): `tools/make_tiles.sh`
cuts them from the newest [Protomaps](https://protomaps.com/) build.

## License

The code is under the MIT License (see `LICENSE`). The libraries and fonts it
bundles keep their own licenses: MapLibre GL JS, PMTiles, Protomaps basemaps
and Noto Sans in `site/vendor/licenses/`, Rubik in `site/fonts/`. Map
data © OpenStreetMap contributors. Addresses are placed with NYC Planning
Labs' [GeoSearch](https://geosearch.planninglabs.nyc/).
