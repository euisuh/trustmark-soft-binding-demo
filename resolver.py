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

    def register(self, bits, manifest, registered_at, fingerprint=None, image=None):
        """image: the registered PIL image; the resolver computes its dhash itself (preferred, a client-supplied
        fingerprint can be forged). fingerprint: precomputed dhash, for recorded results that carry no pixels."""
        if image is not None:
            fingerprint = dhash(image)
        self.store.setdefault(bits, []).append((registered_at, manifest, fingerprint))

    def resolve(self, bits):
        """Naive: newest registration wins. Returns a manifest or None."""
        hits = self.store.get(bits)
        return max(hits, key=lambda h: h[0])[1] if hits else None

    def resolve_checked(self, bits, fingerprint=None, t=10, image=None):
        """Mitigation for the overwrite: returns (manifest for bits, its registered_at, look-alike registrations).

        Look-alikes are registrations under a *different* ID whose image fingerprint is within Hamming
        distance t of the query image, as [(registered_at, manifest)] earliest first. They are not filtered by
        time: compare each timestamp with the queried one to see who registered first (an attacker can
        register before the owner). Fingerprints come from dhash() at register time.
        Limit: dhash has no flip or crop invariance, so a mirrored or cropped copy evades it.
        """
        if image is not None:
            fingerprint = dhash(image)
        hits = self.store.get(bits)
        own_at, own, _ = max(hits, key=lambda h: h[0]) if hits else (None, None, None)
        conflicts = sorted(((at, m) for other, hs in self.store.items() if other != bits
                            for at, m, fp in hs if fp is not None and (fp ^ fingerprint).bit_count() <= t),
                           key=lambda h: h[0])
        return own, own_at, conflicts

    def resolve_all(self, bits):
        """Every registration under this exact ID, earliest first. Covers duplicate registration of the same ID only;
        an overwrite changes the ID, so use resolve_checked for that."""
        return [h[1] for h in sorted(self.store.get(bits, []), key=lambda h: h[0])]
