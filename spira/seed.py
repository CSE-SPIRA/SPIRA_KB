"""목표마다 cue 종류와 함께 쓰는 물건 후보를 뽑는다 (config/lists/seed_with.yaml).

- 30%(no_seed_ratio)는 아무것도 주지 않는다. from: none 의도도 주지 않는다
- 나머지는 cue 종류 2개를 share 비율대로 뽑는다 (같은 종류 두 번은 안 됨)
  - 종류가 single_kind_below개 미만이면 1개만 뽑는다 (두 번째 cue는 생성 모델이 정의에서 고른다)
  - 조건부 종류끼리는 overlap이 하나도 겹치지 않을 때만 짝이 된다
  - slots(아이 생일)은 칸마다 1개씩 뽑는다
- 뽑힌 종류에 with 후보가 있으면 가중치대로 with_shown개를 골라 붙인다
  ("같은 의도 cue와 겹침" 표시가 있는 후보는 보여 주지 않는다)
"""

from __future__ import annotations

import random

from spira import config

SAME_INTENT_MARK = "같은 의도"


def load() -> dict:
    return config.load_list("seed_with")


def _weighted(rng: random.Random, items: list, weights: list):
    return rng.choices(items, weights=weights)[0]


def _pair_ok(a: dict, b: dict) -> bool:
    if a.get("conditional") and b.get("conditional"):
        return not set(a.get("overlap", [])) & set(b.get("overlap", []))
    return True


def kinds_of(entry: dict) -> list[dict]:
    """의도 하나의 cue 종류 전체 (slots면 칸을 이어 붙인다)."""
    if "slots" in entry:
        return [k for slot in entry["slots"].values() for k in slot]
    return entry.get("kinds", [])


def pairs_possible(kinds: list[dict]) -> bool:
    return any(_pair_ok(a, b) for i, a in enumerate(kinds) for b in kinds[i + 1:])


def _pick_kinds(rng: random.Random, entry: dict, single_below: int) -> list[dict]:
    if "slots" in entry:
        return [_weighted(rng, slot, [k["share"] for k in slot]) for slot in entry["slots"].values()]
    kinds = entry.get("kinds", [])
    if not kinds:
        return []
    first = _weighted(rng, kinds, [k["share"] for k in kinds])
    if len(kinds) < single_below:
        return [first]
    for _ in range(20):
        rest = [k for k in kinds if k is not first and _pair_ok(first, k)]
        if rest:
            return [first, _weighted(rng, rest, [k["share"] for k in rest])]
        first = _weighted(rng, kinds, [k["share"] for k in kinds])   # 짝이 없는 종류면 첫 종류를 다시 뽑는다
    return [first]


def _pick_with(rng: random.Random, kind: dict, shown: list[int]) -> list[str]:
    marks = kind.get("marks", {})
    pool = {n: w for n, w in kind.get("with", {}).items() if not str(marks.get(n, "")).startswith(SAME_INTENT_MARK)}
    if not pool:
        return []
    k = min(len(pool), rng.randint(*shown))
    names, weights = list(pool), list(pool.values())
    out = []
    for _ in range(k):   # 가중치대로, 같은 후보는 한 번만
        x = _weighted(rng, names, weights)
        i = names.index(x)
        names.pop(i)
        weights.pop(i)
        out.append(x)
    return out


def draw(rng: random.Random, intent_id: str, cfg: dict | None = None) -> dict:
    """목표에 붙일 칸. 비어 있으면 {}: {"cue_kinds": [...], "with_hints": {종류: [후보...]}}"""
    cfg = cfg or load()
    entry = cfg.get("intents", {}).get(intent_id)
    d = cfg["draw"]
    if not entry or entry.get("from") == "none":
        return {}
    if rng.random() < d["no_seed_ratio"]:
        return {}
    picked = _pick_kinds(rng, entry, d["single_kind_below"])
    if not picked:
        return {}
    hints = {k["kind"]: w for k in picked if (w := _pick_with(rng, k, d["with_shown"]))}
    out = {"cue_kinds": [k["kind"] for k in picked]}
    if hints:
        out["with_hints"] = hints
    return out


def check(intent_ids: set[str]) -> list[str]:
    """seed_with.yaml 점검 (config.check에서 부른다)."""
    problems = []
    cfg = load()
    if not cfg:
        return ["seed_with.yaml이 없음"]
    ents = cfg.get("intents", {})
    if set(ents) != intent_ids:
        problems.append(f"seed_with: 의도 목록이 intents.yaml과 다름 (없음 {sorted(intent_ids - set(ents))}, "
                        f"모름 {sorted(set(ents) - intent_ids)})")
    for i, e in ents.items():
        if e.get("from") == "none":
            continue
        kinds = kinds_of(e)
        if not kinds:
            problems.append(f"seed_with {i}: cue 종류가 없음")
        for k in kinds:
            if not k.get("share", 0) > 0:
                problems.append(f"seed_with {i} · {k.get('kind')}: share가 0보다 커야 함")
            bad = [x for x in k.get("overlap", []) if x not in intent_ids]
            if bad:
                problems.append(f"seed_with {i} · {k['kind']}: overlap에 없는 의도 {bad}")
        if "slots" not in e and len(kinds) >= cfg["draw"]["single_kind_below"] and not pairs_possible(kinds):
            problems.append(f"seed_with {i}: 짝지을 수 있는 cue 종류 조합이 없음")
    return problems
