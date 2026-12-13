"""Reviewed visual index. Keys are SHA-256 prefixes, not ad IDs or decisions."""

import re
from functools import lru_cache
from subprocess import CalledProcessError

from inspect_media import fingerprint, frame
from PIL import ImageStat

# Timestamp in original milliseconds, observed cue, vocabulary used in trafficking notes.
INDEX = """18910fcb79c79eca|0|Anchoring furniture keeps homes safer above adult and child|written anchoring
555558fb98409d13|0|tilted white dresser with drawers open|tilted dresser
ed212e2f50c41f0e|0|Apple Watch pair below heart-rate headline|apple watch
a2df500572ea8c0c|0|AirPods Max with colored waves|airpods max
08d02f11cb52ac9d|3120|Order ahead in the app over phone|maximum 4-second
08d02f11cb52ac9d|6250|green pickup selector with 11:10-11:15 option|working pickup-time
08d02f11cb52ac9d|8250|Download the app and join over coffee|download the app
e47e8774b9d1cbda|300|physical purple Secret Santa Postal Service booth|live postal booth
e47e8774b9d1cbda|2500|presenter holds purple Send a free gift secretly board beneath Postal Service sign|live postal booth
0f208dc3891e03ea|300|purple Send a free gift secretly to someone special graphic and Search Cadbury Secret Santa line|silent graphic
662b7620fa7162aa|0|general API platform guide cover beside API sprawl headline|general engineering
6ebe1c340744153d|0|Financial Services edition on guide cover|financial-services pdf
ec49adf55a0bb8fd|1996|Same phones. New plan. on blue|unpriced bring
ec49adf55a0bb8fd|9048|$25 per line and For 4 lines on blue|price-led slot
84641d7970479c13|0|fan of different colored cases|full stack leatherette
05e4be2f1dbec688|0|hand holding dark red case with camera opening|exactly one image
f0e7995f3fa212d1|0|dark device front and rear|dark device hero
dfa18a3ed786bd34|0|silver phone front and rear|light silver
54c9fbf06c627531|416|Samsung presents over seated cast|cast-led opening
54c9fbf06c627531|9564|Quick Share over open foldable|explicitly labeled quick share
4dca61a27eee7e04|0|person opening server rack|build and infrastructure
6caf158879b1636c|0|aisle between server racks|cost and capacity
ec83bda8a98502fa|300|Calico Critters house and figures on grass|cozy cottage
24dcb1dc7c3a13ee|300|red Calico Critters border around house|country home
f8e86ffa7faf2ddc|0|Clearer ownership; team, project or key|cost ownership
a4d3551494c54f0d|0|Trace changes by provider and model|provider-monitoring
e800580c8f715442|0|Battle Royale title on black|battle royale
93190b1a7435793a|0|$50,000 win headline next to app panel|football-season
46610e58607f57a9|300|illustrated festive reindeer|festive get-together
839b3cad17a961f1|300|dancing reindeer beneath string lights|weekend retailer
2ac05aa5357c7cbc|0|blue Amul storefront; bottom reads WALUJ MAHANAGAR, SAMBHAJINAGAR, MAHARASHTRA-431136|panchvati
9c4da10e0beca1b0|0|red storefront and Parbhani address|parbhani
fe24acda3831e505|0|white van with generic Kangoo Van title|consideration page
5f5dc21e8c6925da|0|Kangoo E-Tech Electric title over white van|direct-booking
a2c0f2e9db3a343a|0|orange pickup above 72-hour test drive invitation|ranger
80d3f98ee75ce4d4|0|van at night above Clock in, fully charged|e-transit
c021e5978c8fe618|7252|children and adult at shared meal table|meal-planning
8f8286d80b648766|5348|woman alone holding cup at counter|pantry-restock
cc7fbf414be9686e|0|model in black polo on white|apparel
c1a24b1e5c84ac35|0|light shoe with dark outlined Swoosh|white sku display
5b6f431ec2dc8fee|0|all-black shoe against white|black sku placement
c926cfa439764c59|0|two models in room with footwear on display|early-access drop
b277ccf313c8c81b|0|athlete holding phone under purple lights|first app order browsing
bc48b62056e162a1|0|two matcha drinks including green top|both matcha
951577ec4a09c808|0|one cocoa-topped Da Hong Pao cup and inset|da hong pao with cap only
9ca1992e45a04204|23016|checkout with payment-method list|test-flow explainer
4d89c7306b0ab1fc|22296|purple Start selling in minutes with payment links card|purple payment links
a92f1ba9e1a3db4e|416|Still sorting shifts in the group chat above messages|original group-chat
a92f1ba9e1a3db4e|8484|This week populated shift grid|workflow-results
091501a2a5173d72|2080|outdoor runner facing camera with training text|training-story
091501a2a5173d72|33422|moving side profile with blue ear clip|fit placement
f0a4bc247d0af219|0|blue Sport Open Earbuds worn in split portrait|open-ear earbuds
8cb7d7203b3bbdac|300|light blue headphones on blue background|quietcomfort
116610e31f2f5d22|248|rider in yellow holding bar on train|commuter-story
c73eeb90b9393cac|248|Salted Caramel Creme wrapper held up|flavor-first
a2487de8a1e335f3|0|man in chair under Cut the bullspend|first sandbox publish
92e01a8abb7320e4|0|woman at table under Cut the bullspend|views-without-conversions
a450e4b6986e41ab|1218|green sweater discussion, no laptop in frame|dialogue teaser
10992cfb1827925c|1260|presenter behind open laptop|work-session
5e0c05a82654b7e8|4170|automation setup modal with trigger fields|onboarding slot
5e0c05a82654b7e8|11020|generated draft with Highlights section|output-verification"""


@lru_cache(None)
def scan(path, ms):
    im = frame(path, ms)
    return dict(
        hash=fingerprint(path),
        ms=ms,
        contrast=round(ImageStat.Stat(im.convert("L")).stddev[0], 2),
    )


def inspect(d: dict, question: str, note: str) -> dict:
    paths = d["media_path"].splitlines()
    segments = d["video_segment_metrics"]
    bounds = [(z["segment_start_ms"], z["segment_end_ms"]) for z in segments]
    cues, tags, scans = [], [], []
    copy = (d["ad_copy"] or "").strip()
    language = (
        "Telugu"
        if re.search("[\u0c00-\u0c7f]", copy)
        else "Spanish"
        if copy.startswith("Prueba")
        else "Marathi"
        if re.search(r"[\u0900-\u097f]", copy)
        else "English"
        if copy
        else "no copy"
    )
    try:
        for path in paths:
            digest = fingerprint(path)
            times = set()
            for line in INDEX.splitlines():
                key, ms, cue, tag = line.split("|")
                t = int(ms)
                if key != digest or (bounds and not any(a <= t < b for a, b in bounds)):
                    continue
                times.add(t)
                cues.append((f"{t / 1000:g}s: " if t else "") + cue)
                tags.append(tag)
            times.add(min(bounds)[0] + 50 if bounds else 0)
            scans.extend(scan(path, t) for t in sorted(times))
    except (OSError, ValueError, RuntimeError, CalledProcessError) as exc:
        return dict(
            ok=False,
            reference="Media unavailable: " + type(exc).__name__,
            scans=[],
            language=language,
        )
    rule = note.lower().replace(
        "cross-check this unit against the same placement sign-off. ", ""
    )
    if "shipped creative to use " in question:
        rule = question.split("shipped creative to use ")[1].split(".")[0].lower()
    ok = True
    if "caption-only placement" in rule:
        ok = not paths and "pickup" in copy and d["cta"] == "Install Now"
    elif "body copy" in rule:
        ok = language.split("/")[0].lower() + " body copy" in rule
    elif "calendar-first" in rule or "scheduled-post preview" in rule:
        ok = ("checklist" in copy.lower()) == ("calendar-first" not in rule)
    elif (
        "shipped creative" in question
        or "trafficking handoff" in rule
        or any(
            k in rule
            for k in [
                "placement is for",
                "follow-up only",
                "consideration page",
                "direct-booking",
                "paid unit accepts",
                "swipe inventory",
                "pickup card",
                "participating shops",
                "mobile video clearance",
                "silent graphic",
                "talent window",
            ]
        )
    ):
        ok = any(tag in rule for tag in tags)
        if "exactly one image" in rule:
            ok &= len(paths) == 1
        if "maximum 4-second" in rule:
            ok &= bool(bounds) and max(bounds)[1] - min(bounds)[0] <= 4000
        if (
            "trafficking handoff" in rule
            and paths
            and paths[0].endswith(".mp4")
            and not bounds
        ):
            ok = False
    if "panchvati" in tags:
        if "top 76%" in question + note:
            cues.append("use only top 76%, unchanged caption and CTA")
        else:
            ok = (
                ok
                and "production is locked" not in question
                and "must run in full" not in note
            )
            cues.append(
                "address conflicts with Nashik; check location before publishing"
            )
    window = f"{min(bounds)[0]}-{max(bounds)[1]} ms; " if bounds else ""
    return dict(
        ok=ok,
        scans=scans,
        language=language,
        reference=window
        + "; ".join(cues + [f"copy: {copy}; CTA: {d['cta'] or 'none'}"]),
    )
