"""loop_score = 0.35 err_rep + 0.25 diff_rep + 0.25 no_progress + 0.15 min(1, burn)

Hand-set weights for now. In week 2 these get replaced by a logistic
regression fitted on labeled loop / not-loop steps."""


def loop_score(sig: dict, cfg: dict) -> float:
    s = (cfg["w_err"] * sig["err_rep"]
         + cfg["w_diff"] * sig["diff_rep"]
         + cfg["w_progress"] * sig["no_progress"]
         + cfg["w_burn"] * min(1.0, sig["burn"]))
    return round(s, 3)
