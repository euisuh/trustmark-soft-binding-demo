"""Toy soft-binding resolver: a manifest store keyed by decoded TrustMark ID.

Not the C2PA Soft Binding Resolution API; it models only the lookup, to show the overwrite forgery:
register A's manifest, overwrite the watermark with B, and the image resolves to B's manifest.
"""


def dhash(image, size=8):
    """64-bit difference hash of a PIL image: survives small pixel changes such as a watermark."""
    px = image.convert('L').resize((size + 1, size)).tobytes()
    bits = 0
    for row in range(size):
        for col in range(size):
            bits = bits << 1 | (px[row * (size + 1) + col] > px[row * (size + 1) + col + 1])
    return bits


class Resolver:
    def __init__(self):
        self.store = {}  # id -> [(registered_at, manifest)]

    def register(self, bits, manifest, registered_at, fingerprint=None):
        """fingerprint: optional dhash() of the registered image, used by resolve_checked."""
        self.store.setdefault(bits, []).append((registered_at, manifest, fingerprint))

    def resolve(self, bits):
        """Naive: newest registration wins. Returns a manifest or None."""
        hits = self.store.get(bits)
        return max(hits, key=lambda h: h[0])[1] if hits else None

    def resolve_checked(self, bits, fingerprint, t=10):
        """Mitigation for the overwrite: returns (manifest for bits, earlier look-alike registrations).

        Conflicts are registrations under a *different* ID whose image fingerprint is within Hamming
        distance t of the query image, earliest first. Fingerprints come from dhash() at register time.
        """
        own = self.resolve(bits)
        conflicts = sorted((at, m) for other, hits in self.store.items() if other != bits
                           for at, m, fp in hits if fp is not None and (fp ^ fingerprint).bit_count() <= t)
        return own, [m for _, m in conflicts]

    def resolve_all(self, bits):
        """Every registration under this exact ID, earliest first. Covers duplicate registration of the same ID only;
        an overwrite changes the ID, so use resolve_checked for that."""
        return [h[1] for h in sorted(self.store.get(bits, []), key=lambda h: h[0])]
