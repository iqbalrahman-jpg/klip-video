from __future__ import annotations

import re
from typing import Any, Dict, List, Sequence

HOOK_WORDS = {
    "actually",
    "but",
    "mistake",
    "secret",
    "truth",
    "never",
    "always",
    "why",
    "how",
    "important",
    "biggest",
    "surprised",
    "masalah",
    "rahasia",
    "ternyata",
    "jangan",
    "kenapa",
    "bagaimana",
    "penting",
    "terbesar",
}
FILLERS = {"um", "uh", "erm", "hmm", "anu", "eee"}


def local_score(segment: Dict[str, Any]) -> float:
    text = str(segment.get("transcript", "")).strip()
    words = re.findall(r"[\w']+", text.lower())
    if not words:
        return 0.0
    duration = max(1.0, float(segment["end"]) - float(segment["start"]))
    density = min(25.0, len(words) / duration * 12)
    length_fit = max(0.0, 20.0 - abs(duration - 48) * 0.45)
    hook = min(25.0, sum(1 for word in words if word in HOOK_WORDS) * 5)
    punctuation = min(15.0, text.count("?") * 6 + text.count("!") * 4)
    filler_penalty = min(18.0, sum(1 for word in words if word in FILLERS) * 2)
    return round(density + length_fit + hook + punctuation - filler_penalty, 3)


def select_for_ai(segments: Sequence[Dict[str, Any]], limit: int = 25) -> List[Dict[str, Any]]:
    scored = []
    for index, segment in enumerate(segments):
        item = dict(segment)
        item["candidate_id"] = index
        item["local_score"] = local_score(item)
        scored.append(item)
    if len(scored) <= limit:
        return scored

    top_count = max(1, int(limit * 0.65))
    selected = sorted(scored, key=lambda item: item["local_score"], reverse=True)[:top_count]
    selected_ids = {item["candidate_id"] for item in selected}
    remaining_slots = limit - len(selected)
    if remaining_slots:
        step = (len(scored) - 1) / max(1, remaining_slots - 1)
        for slot in range(remaining_slots):
            target = round(slot * step)
            nearby = sorted(
                (item for item in scored if item["candidate_id"] not in selected_ids),
                key=lambda item: abs(item["candidate_id"] - target),
            )
            if nearby:
                selected.append(nearby[0])
                selected_ids.add(nearby[0]["candidate_id"])
    return sorted(selected, key=lambda item: item["start"])
