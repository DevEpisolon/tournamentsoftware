"""Pairing rules. Plain Python with no database, so they work for any number of players."""


def round_count(players):
    """Rounds a single elimination bracket needs (the old ceil(log2(players)))."""
    return (players - 1).bit_length()


def seed_order(size):
    """Seeds in bracket order, so 1 and 2 can only meet in the final: 8 -> 1 8 4 5 2 7 3 6."""
    order = [1]
    while len(order) < size:
        total = len(order) * 2 + 1
        order = [seed for s in order for seed in (s, total - s)]
    return order


def first_round(players):
    """Pair players in seed order. The top seeds get None (a bye) when the bracket isn't full."""
    size = 2 ** round_count(len(players))
    slots = [players[s - 1] if s <= len(players) else None for s in seed_order(size)]
    return list(zip(slots[::2], slots[1::2]))


def round_robin(players):
    """Circle method: everyone meets everyone once and nobody plays twice in a round."""
    ring = list(players)
    if len(ring) % 2:
        ring.append(None)  # whoever draws None sits the round out
    half = len(ring) // 2
    rounds = []
    for _ in range(len(ring) - 1):
        pairs = zip(ring[:half], reversed(ring[half:]))
        rounds.append([p for p in pairs if None not in p])
        ring.insert(1, ring.pop())
    return rounds
