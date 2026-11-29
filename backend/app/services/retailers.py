"""What each retailer accepts, as rules the readiness check applies.

The numbers come from the retailers' published audio and artwork requirements as they stood
when this was written (ACX's audio submission requirements in particular, which Spotify and
the aggregators follow closely). They change rarely but they do change: confirm them against
each retailer's current guide before relying on a package, and update them here.

None of these retailers offers a public API for a publisher to upload an audiobook, so a
package is uploaded through the retailer's own portal (or sent to a distributor). See PLAN.
"""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class RetailerSpec:
    slug: str
    name: str
    portal: str  # where a person uploads the package
    portal_url: str
    min_bitrate_kbps: int = 192
    require_cbr: bool = True
    sample_rate_hz: int = 44_100
    max_chapter_minutes: int = 120
    peak_max_db: float = -3.0
    rms_min_db: float = -23.0
    rms_max_db: float = -18.0
    noise_floor_max_db: float = -60.0
    head_room_tone_s: tuple[float, float] = (0.5, 1.0)
    tail_room_tone_s: tuple[float, float] = (1.0, 5.0)
    cover_min_px: int = 2400
    requires_isbn: bool = False
    # Length of the retail sample the package includes.
    sample_seconds: tuple[int, int] = (60, 300)
    steps: tuple[str, ...] = field(default_factory=tuple)
    note: str = ""


RETAILERS: dict[str, RetailerSpec] = {
    spec.slug: spec
    for spec in (
        RetailerSpec(
            slug="acx",
            name="Audible (ACX)",
            portal="ACX",
            portal_url="https://www.acx.com",
            steps=(
                "Sign in to ACX and claim the title (or add it if it has no print or ebook edition).",
                "Choose 'I have this book in audio' and fill in the details from metadata/details.txt.",
                "Upload each file in audio/ to its section, in order.",
                "Upload sample.mp3 as the retail sample.",
                "Upload cover.jpg as the cover art.",
                "Submit for review. ACX's audio QA usually takes 10 to 14 business days.",
            ),
            note="ACX distributes to Audible, Amazon and Apple Books when you choose exclusive distribution.",
        ),
        RetailerSpec(
            slug="apple",
            name="Apple Books",
            portal="an approved audiobook aggregator",
            portal_url="https://authors.apple.com",
            cover_min_px=3000,
            requires_isbn=True,
            steps=(
                "Apple takes audiobooks through approved aggregators, not direct upload: pick one"
                " (for example Spotify for Authors or Author's Republic) or your existing distributor.",
                "Create the title there with the details from metadata/details.txt and the ISBN.",
                "Upload the files in audio/ in order, cover.jpg as the cover and sample.mp3 as the sample.",
                "Choose Apple Books as a sales channel and submit.",
            ),
            note="Confirm requirements with the aggregator you use. Apple asks for an ISBN and larger art.",
        ),
        RetailerSpec(
            slug="spotify",
            name="Spotify",
            portal="Spotify for Authors",
            portal_url="https://authors.spotify.com",
            steps=(
                "Sign in to Spotify for Authors and create a new audiobook.",
                "Fill in the details from metadata/details.txt.",
                "Upload the files in audio/ in order, cover.jpg as the cover and sample.mp3 as the sample.",
                "Choose where it is sold (Spotify, and other stores the platform distributes to) and submit.",
            ),
            note="Spotify for Authors can also distribute to other stores, including Apple Books.",
        ),
    )
}
