"""Toy soft-binding resolver: a manifest store keyed by decoded TrustMark ID.

Not the C2PA Soft Binding Resolution API; it models only the lookup, to show the overwrite forgery:
register A's manifest, overwrite the watermark with B, and the image resolves to B's manifest.
"""


class Resolver:
    def __init__(self):
        self.store = {}  # id -> [(registered_at, manifest)]

    def register(self, bits, manifest, registered_at):
        self.store.setdefault(bits, []).append((registered_at, manifest))

    def resolve(self, bits):
        """Naive: newest registration wins. Returns a manifest or None."""
        hits = self.store.get(bits)
        return max(hits, key=lambda h: h[0])[1] if hits else None

    def resolve_all(self, bits):
        """Mitigation: every candidate, earliest registration first, so a consumer sees conflicts."""
        return [m for _, m in sorted(self.store.get(bits, []), key=lambda h: h[0])]
