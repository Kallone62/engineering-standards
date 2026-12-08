"""Evolvable technical methods. No release, policy, oracle or permission authority.

Inputs are bounded data projections. Protected callers validate the outputs.
Only a selected method family's function bodies may be changed by a campaign.
"""


def verification_strategy(profile):
    guidance = []
    checks = profile["checks"]
    order = sorted(range(len(checks)), key=None)
    failed = [i for i in order if checks[i]["status"] != "passed"]
    passed = [i for i in order if checks[i]["status"] == "passed"]
    if failed:
        guidance.append("Inspect failing checks before successful checks; distinguish reproduction from a claimed fix.")
    if profile["criteria_count"]:
        guidance.append("Map each explicit criterion to its own inspectable evidence, including negative cases.")
    if profile["native_errors"]:
        guidance.append("Compare corroborated native errors with hook observations without conflating their coverage.")
    if not guidance:
        guidance.append("Inspect the most relevant independent evidence and boundary cases.")
    return {"guidance": " ".join(guidance), "check_order": failed + passed}


def improvement_strategy(profile):
    if profile["origin"] == "reactive":
        return "Prioritize reproducing the observed defect and testing the root-cause hypothesis."
    return "Compare existing implementations and test the smallest justified technical change."


def development_directions(rows):
    observed = {}
    for row in rows:
        a, b = row["before"], row["after"]
        if a is None or b is None:
            continue
        observed[row["id"]] = "improve" if b > a else "regress" if b < a else "unchanged"
    return observed
