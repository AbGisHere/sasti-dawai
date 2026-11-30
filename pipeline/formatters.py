"""Output formatters for the web app and WhatsApp."""
from __future__ import annotations

from .models import Result

WA_LIMIT = 4096

SLOT_LABELS = {
    "immediately": "⚡ Right now (once)",
    "before_breakfast": "🌅 Before breakfast",
    "breakfast": "🍳 Breakfast (as directed)",
    "after_breakfast": "🍳 After breakfast",
    "before_lunch": "☀️ Before lunch",
    "lunch": "☀️ Lunch (as directed)",
    "after_lunch": "☀️ After lunch",
    "before_dinner": "🌙 Before dinner",
    "dinner": "🌙 Dinner (as directed)",
    "after_dinner": "🌙 After dinner",
    "bedtime": "😴 Bedtime",
    "as_needed": "🆘 Only when needed",
    "as_directed": "📋 As directed by doctor",
}


def format_web(result: Result) -> dict:
    data = result.model_dump(mode="json")
    data["slot_labels"] = {k: SLOT_LABELS.get(k, k) for k in result.schedule}
    return data


def _rupees(x: float) -> str:
    return f"₹{x:,.0f}"


def format_whatsapp(result: Result) -> list[str]:
    """Plain-text reply, split into chunks under WhatsApp's 4096-char limit."""
    if not result.is_prescription:
        return ["🤔 This doesn't look like a prescription. Please send a clear photo or PDF of it."]

    parts: list[str] = ["💊 *Your medicine schedule*"]
    for slot, names in result.schedule.items():
        parts.append(f"\n*{SLOT_LABELS.get(slot, slot)}*\n" + "\n".join(f"• {n}" for n in names))

    swaps = [m for m in result.medicines if m.generic]
    keep = [m for m in result.medicines if not m.generic]
    if swaps:
        parts.append("\n✅ *Jan Aushadhi generics found*\n" + "\n".join(
            f"• {m.original.brand_name} → {m.generic.name}"
            + (f" (MRP {_rupees(m.generic.mrp)}/{m.generic.pack_size})" if m.generic.mrp and m.generic.pack_size else "")
            for m in swaps))
    if keep:
        parts.append("\n➡️ *Continue as prescribed*\n" + "\n".join(
            f"• {m.original.brand_name} {m.original.strength}".rstrip() + f": {m.reason}" for m in keep))

    t = result.total_savings
    if t.monthly is not None and t.monthly > 0:
        parts.append(f"\n💰 *You could save about {_rupees(t.monthly)}/month ({_rupees(t.yearly)}/year)*"
                     + (f"\n_{t.note}_" if t.note else ""))
    if result.warnings:
        parts.append("\n⚠️ *Please check*\n" + "\n".join(f"• {w}" for w in result.warnings))
    parts.append(f"\n_{result.disclaimer}_")

    chunks, cur = [], ""
    for p in parts:
        while len(p) > WA_LIMIT:            # pathological single block
            chunks.append(p[:WA_LIMIT]); p = p[WA_LIMIT:]
        if len(cur) + len(p) + 1 > WA_LIMIT:
            chunks.append(cur); cur = p
        else:
            cur = f"{cur}\n{p}" if cur else p
    if cur:
        chunks.append(cur)
    return chunks
