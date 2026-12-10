"""What the models are asked, and the shape of their answers.

The decide prompt is the classifier spike's (spikes/classifier/classify.py in
giving-advisor), with two additions: in_nyc and neighborhood.
"""

from ..listing import RawListing, wall
from ..taxonomy import FILTERS, KIND_TO_TAB

DATED = {kind: [f.key for f in FILTERS[tab]] for kind, tab in KIND_TO_TAB.items()}
ALL_FILTERS = sorted({k for keys in DATED.values() for k in keys})
TEXT = {"type": ["string", "null"]}

SCREEN_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["maybe_giving"],
    "properties": {"maybe_giving": {"type": "boolean"}},
}

# The plan's one-line screen kept 35% of a random sample (open mics, talks); this one keeps 10%
# and still kept all 58 giving listings in the spike sample (measured 2026-12-08).
SCREEN_SYSTEM = (
    "You screen New York City event listings for the NYC Giving Map, a map of ways the public can give back. "
    "Answer maybe_giving true if this listing could be a way for the public to give time, money or goods: "
    "volunteering (a shift, a cleanup, tutoring, a phone bank), a fundraiser or benefit for a cause, or a drive "
    "collecting goods or blood. Also true if the organizing group runs a food pantry, soup kitchen, community fridge "
    "or meal program. Ordinary events (shows, open mics, classes, talks, tours, parties, markets) are false unless "
    "the listing says money or goods go to a cause, or invites volunteers. Answer true when unsure."
)

DECIDE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["kind", "in_nyc", "runs_food_program", "filters", "title", "group", "start", "end", "address",
                 "neighborhood", "what_helps", "who_can_come", "evidence", "confidence"],
    "properties": {
        "kind": {"type": "string", "enum": ["volunteer", "fundraiser", "drive", "not_giving", "help_for_recipients"]},
        "in_nyc": {"type": "boolean"},
        "runs_food_program": {"type": "boolean"},
        "filters": {"type": "array", "items": {"type": "string", "enum": ALL_FILTERS}},
        "title": {"type": "string"},
        "group": TEXT,
        "start": TEXT,
        "end": TEXT,
        "address": TEXT,
        "neighborhood": TEXT,
        "what_helps": TEXT,
        "who_can_come": TEXT,
        "evidence": {
            "type": "object",
            "additionalProperties": False,
            "required": ["kind", "date", "place"],
            "properties": {"kind": {"type": "string"}, "date": TEXT, "place": TEXT},
        },
        "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
    },
}

DECIDE_SYSTEM = f"""You sort New York City event listings for the NYC Giving Map, a map of ways the public can give back.

Decide the kind:
- volunteer: members of the public can come and give their time (a shift, a cleanup, tutoring, a phone bank, a rally). A food pantry, soup kitchen or meal program counts when the listing invites volunteers.
- fundraiser: an event whose purpose is raising money for a cause or group (a benefit show, a bake sale, trivia for a cause, a gala, a charity run, a matching campaign).
- drive: people are asked to bring goods or blood by a date (coats, toys, food, books, supplies, blood).
- help_for_recipients: only the hours when people in need can come get help (when a pantry hands out food, a free meal, a clinic), with no call for volunteers. The map will follow these up separately to find the group's volunteer page.
- not_giving: anything else, including events that merely mention a word like "soup", "rally" or "distribution".

Filters (only for volunteer, fundraiser or drive; pick one or two that fit, from that kind's list):
- volunteer: {", ".join(DATED["volunteer"])}
- fundraiser: {", ".join(DATED["fundraiser"])}
- drive: {", ".join(DATED["drive"])}

Then fill in the facts, using only what the listing says:
- in_nyc: true only if the event takes place in one of the five boroughs; an online event is false.
- title: a short plain title.
- group: the organizing group, if named.
- start, end: ISO local date-times in New York (YYYY-MM-DDTHH:MM), if stated.
- address: the street address or venue, if stated.
- neighborhood: the NYC neighborhood, if the listing names one.
- what_helps: what a person would do or bring, in at most 20 plain words.
- who_can_come: who may take part and how (sign-up, walk-in, ages), in at most 15 words.
- evidence: short exact quotes from the listing that support the kind, the date and the place.
Leave a field null when the listing does not say it. Never guess or invent.
Visitors read these fields on the map, so write only what the listing says: never note that something is missing or not stated. Leave that part out, or the whole field null.
runs_food_program: true if the organizing group runs a food pantry, soup kitchen, community kitchen, community fridge or meal program, whatever the kind.
confidence: how sure you are about the kind."""


def listing_text(raw: RawListing) -> str:
    fields = (
        ("Title", raw.title),
        ("Starts", wall(raw.start)),
        ("Ends", wall(raw.end)),
        ("Where", raw.location),
        ("Found on", raw.source),
        ("Link", raw.url),
        ("Description", raw.description),
    )
    return "\n".join(f"{label}: {value}" for label, value in fields if value)



def entry_text(raw: RawListing, note: str | None) -> str:
    """What Sonnet reads for an entry a visitor added: the page, then the visitor's line, marked as no evidence.
    The gate checks quotes against listing_text(raw) alone, which never holds the line."""
    if not note:
        return listing_text(raw)
    return (f"{listing_text(raw)}\n\nA visitor who sent this link wrote: {note}\n"
            "(Use it only to find the right part of the page. It is not part of the listing and is never evidence.)")

# A newsletter is read whole: one call per email, one item per way to give it announces. The rules for each item are
# the decide prompt's, with "the listing" read as "the email".
NEWSLETTER_SYSTEM = (
    "You read one newsletter email for the NYC Giving Map, a map of ways the public can give back in New York City. "
    "List each way to give that the email announces, one item per way to give (a volunteer shift, a fundraiser, a "
    "drive, or a group's hours for people in need). Leave out everything else; an email that announces none gives "
    "an empty list.\n\n"
    "For each item, pick its link by its number in the email's Links list: the link that leads to that event or "
    "drive. Null if none fits. When the email names only a day and month, the year is the one that makes the date "
    "fall on or after the email's Sent date.\n\n"
    + DECIDE_SYSTEM.split("\n", 1)[1].replace("the listing", "the email").replace("listing", "email")
)


def newsletter_schema() -> dict:
    item = {**DECIDE_SCHEMA, "required": [*DECIDE_SCHEMA["required"], "link"],
            "properties": {**DECIDE_SCHEMA["properties"], "link": {"type": ["integer", "null"]}}}
    return {"type": "object", "additionalProperties": False, "required": ["items"],
            "properties": {"items": {"type": "array", "items": item}}}
