"""Editorial preview fixtures, with fictional content and repo-local raster artwork."""

import base64
import json
import re
from functools import lru_cache


@lru_cache(maxsize=4)
def read_sample_data(root):
    contexts = json.loads((root / "samples" / "contexts.json").read_text(encoding="utf-8"))
    images = {}
    for asset in ("valley", "portrait"):
        data = (root / "samples" / f"editorial-{asset}.jpg").read_bytes()
        images[asset] = "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii")
    return contexts, images


def sample_entries(layout, language):
    if layout == "quiz":
        labels = ["Millimeters", "Kilograms", "Degrees", "Minutes"] if language == "en" else [
            "मिलिमिटर", "किलोग्राम", "डिग्री", "मिनेट",
        ]
        return [{"label": f"{letter}  {label}"} for letter, label in zip("ABCD", labels)]
    if layout == "timeline":
        labels = ["08:00 · First report", "11:20 · Review", "16:30 · Update"] if language == "en" else [
            "०८:०० · पहिलो जानकारी", "११:२० · समीक्षा", "१६:३० · अद्यावधिक",
        ]
    elif layout in {"meter", "donut"}:
        labels = (["On foot", "Other modes"] if layout == "donut" else ["Finished", "Still working"]) if language == "en" else (
            ["पैदल", "अन्य साधन"] if layout == "donut" else ["पूरा गरेका", "बाँकी"],
        )
        return [{"label": label, "detail": f"{number}%", "value": number}
                for label, number in zip(labels, (64, 36))]
    elif layout in {"bars", "market", "matrix", "versus", "ranking"}:
        labels = ["Morning", "Midday", "Evening"] if language == "en" else ["बिहान", "मध्यान्ह", "साँझ"]
        count = 2 if layout == "versus" else 3
        return [{"label": label, "detail": f"{number}%", "value": number}
                for label, number in zip(labels[:count], (64, 27, 9))]
    elif layout == "references":
        labels = ["Public register", "Meeting notes", "Field interviews"] if language == "en" else [
            "सार्वजनिक अभिलेख", "बैठकको टिपोट", "स्थलगत अन्तर्वार्ता",
        ]
    elif layout == "verdict":
        labels = ["Claim under review", "Evidence to check", "What remains open"] if language == "en" else [
            "जाँच गर्नुपर्ने दाबी", "हेर्नुपर्ने प्रमाण", "खुला प्रश्न",
        ]
    else:
        labels = ["Review the notice", "Check the location", "Confirm the details"] if language == "en" else [
            "सूचना अध्ययन गर्नुहोस्", "स्थान जाँच गर्नुहोस्", "विवरण पुष्टि गर्नुहोस्",
        ]
    return [{"label": label} for label in labels]


def editorial_fixture(root, entry, language=None):
    contexts, images = read_sample_data(root)
    title = entry["sample_title"]
    title_is_ne = bool(re.search(r"[\u0900-\u097f]", title))
    language = language or ("ne" if title_is_ne else "en")
    category = contexts[entry["category_id"]]
    sample_title, summary = category[language]
    layout = entry["layout"]
    fields = entry["fields"]
    en = language == "en"
    editorial = {
        "language": language,
        "date": "14 June" if en else "१४ असार",
        "website": "example.org",
        "focus": "56% 47%",
    }
    if "featured_image" in fields:
        asset = "portrait" if layout in {"portrait-story", "quote-photo"} else "valley"
        editorial.update(featured_image=images[asset], credit="Illustrative image" if en else "नमुना चित्र")
    if "secondary_image" in fields:
        editorial["secondary_image"] = images["portrait"]
    if "entries" in fields:
        editorial["entries"] = sample_entries(layout, language)
    if "value" in fields:
        editorial["value"] = "64%" if layout in {"meter", "number"} else ("14 JUN" if en else "१४ असार")
    if layout == "donut":
        editorial.update(value="64%", entries=sample_entries(layout, language))
    if "quote" in fields:
        editorial["quote"] = "People plan their day around the route they can count on." if en else "भर पर्न सकिने बाटोले मानिसको दैनिकी तय गर्छ।"
        editorial["speaker"] = "Illustrative speaker" if en else "नमुना वक्ता"
    if "cta" in fields:
        editorial["cta"] = "Read the guide" if en else "मार्गदर्शिका पढ्नुहोस्"
    if "slide" in entry:
        editorial["slide"] = f"{entry['slide']:02d} / 15"
    return {
        "brand_name": "Field Journal" if en else "मैदानी पत्रिका",
        "title": title if title_is_ne != en else sample_title,
        "summary": summary,
        "source": "Editorial demo" if en else "सम्पादकीय नमुना",
        "editorial": editorial,
    }
