"""Editorial copy and gallery assets for the original Form Studio collection."""

FEATURES = {
    "helix-desk-cup": {
        "finish": "Burnt orange",
        "intro": "A fluted desk cup with a wide opening for pens and paintbrushes.",
        "body": "Eighteen flutes spiral around a hollow cup. The broad opening makes it easy to pick out a single brush, and the closed, flat base sits directly on the desk.",
        "views": [
            (
                "main",
                "Studio view",
                "A burnt-orange desk cup with spiral ribs, a gently tapered body and an open rim.",
            ),
            (
                "opening",
                "Opening",
                "Looking into the cup reveals its hollow interior and the thickness of the rounded rim.",
            ),
            (
                "detail",
                "Flute detail",
                "A close view of the helical ribs shows fine horizontal print layers crossing each flute.",
            ),
            (
                "profile",
                "Dimensions",
                "The dimensioned side view shows a height of 96 mm and a maximum width of about 91 mm.",
            ),
        ],
        "preview": "preview.json",
    },
    "rill-pocket-tray": {
        "finish": "Olive",
        "intro": "A shallow tray for keys and rings, with curved edges that make small coins easy to scoop up.",
        "body": "A low olive tray with a long, open basin and a lip that flares gently outward. Rounded corners let small pieces slide into your hand. Its 154 mm length fits a keyring without taking over an entry shelf.",
        "views": [
            (
                "rill-pocket-tray",
                "Studio view",
                "A shallow olive-green tray with an elongated basin, rounded ends and a raised rim.",
            ),
            (
                "rill-pocket-tray-top",
                "Basin",
                "The overhead view shows the open oval basin and the narrow lip following its edge.",
            ),
            (
                "rill-pocket-tray-detail",
                "Rim detail",
                "A close view shows the sloping inner wall meeting a gently rounded olive rim.",
            ),
        ],
        "preview": "rill-pocket-tray-preview.json",
    },
    "arc-card-rest": {
        "finish": "Ink blue",
        "intro": "A slanted slot holds a place card or price tag upright, leaving the text in view.",
        "body": "A single slot runs the length of this low, ink-blue stand. The slot leans back slightly to present a card toward the viewer. The two arched shoulders frame the paper and leave its face in view.",
        "views": [
            (
                "arc-card-rest",
                "Studio view",
                "An ink-blue card stand with a low arched profile and a long slot across its top.",
            ),
            (
                "arc-card-rest-top",
                "Card slot",
                "From above, the narrow slot divides the blue stand lengthwise between two curved shoulders.",
            ),
            (
                "arc-card-rest-detail",
                "Edge detail",
                "A close view of the slot shows its recessed floor and the curve of the blue shoulder.",
            ),
        ],
        "preview": "arc-card-rest-preview.json",
    },
    "pleat-stem-vase": {
        "finish": "Golden sand",
        "intro": "A narrow neck supports a single dried stem. The pleated body opens out below it.",
        "body": "Fourteen soft pleats widen around the belly of the vase, then gather at a narrow neck. The sand-colored finish picks up the change in light from one fold to the next. The model is intended for dry stems.",
        "views": [
            (
                "pleat-stem-vase",
                "Studio view",
                "A sand-colored vase with a rounded, vertically pleated body and a narrow open neck.",
            ),
            (
                "pleat-stem-vase-top",
                "Neck opening",
                "From above, the small neck opening sits at the center of the vase’s fluted shoulders.",
            ),
            (
                "pleat-stem-vase-detail",
                "Pleat detail",
                "A close view shows alternating ridges and shadows across the curved shoulder of the vase.",
            ),
        ],
        "preview": "pleat-stem-vase-preview.json",
    },
}
NEW_DESIGNS = (
    ("rill-pocket-tray", "Rill Pocket Tray", 2, 24),
    ("arc-card-rest", "Arc Card Rest", 1, 12),
    ("pleat-stem-vase", "Pleat Stem Vase", 3, 36),
)


def presentation(model):
    original = FEATURES.get(model["id"], {}) if model.get("gallery") else {}
    views = [
        {"src": "/static/" + stem + ".webp", "label": label, "alt": alt}
        for stem, label, alt in original.get("views", [])
    ]
    if not views:
        views = [
            {
                "src": model["cover"],
                "label": "Studio view",
                "alt": model.get("cover_alt")
                or model["title"]
                + ", cover image supplied by "
                + model["designer"]
                + ".",
            }
        ]
    elif model.get("cover_alt"):
        views[0]["alt"] = model["cover_alt"]
    return {
        "intro": model.get("description") or original.get("intro", ""),
        "body": original.get("body", ""),
        "finish": original.get("finish", ""),
        "views": views,
        "preview": original.get("preview"),
    }
