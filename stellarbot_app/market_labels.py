"""Compact presentation labels; never use these as market identifiers."""
from collections import defaultdict


def pair_key(pair):
    return tuple(value for asset in pair for value in (asset.code, asset.issuer))


def pair_label(pair):
    return "/".join(asset.code for asset in pair)


def pair_tooltip(pair):
    return "\n".join(
        f"{side}: {asset.code} · {asset.issuer or 'native'}"
        for side, asset in zip(("Base", "Quote"), pair)
    )


def pair_labels(pairs):
    """Disambiguate identical symbols in a catalog without displaying addresses."""
    groups = defaultdict(set)
    for pair in pairs:
        groups[pair_label(pair)].add(pair_key(pair))
    return {
        key: label if len(keys) == 1 else f"{label} · {index}"
        for label, keys in groups.items()
        for index, key in enumerate(
            sorted(keys, key=lambda k: tuple(value or "" for value in k)), 1
        )
    }
