"""Pure state aggregation for composite power feedback."""


def aggregate_power(states, mode):
    """Return unknown when any required feedback is missing or non-binary."""
    if not states or any(state not in ("on", "off") for state in states):
        return None
    if mode == "any":
        return "on" in states
    return "off" not in states
