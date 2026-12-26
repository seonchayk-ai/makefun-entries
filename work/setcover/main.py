import random
import sys
from operator import itemgetter
from pathlib import Path
from typing import List, Tuple

_POP16 = [bin(i).count("1") for i in range(65536)]
_HAS_BIT_COUNT = hasattr(int, "bit_count")
_SCALE = 1 << 28

if _HAS_BIT_COUNT:
    _popcount = int.bit_count
else:
    def _popcount(x: int) -> int:
        p = _POP16
        return (
            p[x & 0xFFFF]
            + p[(x >> 16) & 0xFFFF]
            + p[(x >> 32) & 0xFFFF]
            + p[(x >> 48) & 0xFFFF]
        )


def _reduce(rem: int, sets: List[int]) -> Tuple[int, int, List[int]]:
    """Apply exact reduction rules until a fixed point.

    Returns (forced_count, rem_mask, reduced_sets).
    If impossible, returns (-1, 0, []).
    """
    forced = 0
    popcount = _popcount if _HAS_BIT_COUNT else (lambda x: bin(x).count("1"))

    while rem:
        # 1. Trim sets to remaining elements, drop empty & duplicate sets.
        trimmed = set()
        union = 0
        for s in sets:
            t = s & rem
            if t:
                if t == rem:
                    return forced + 1, 0, []
                trimmed.add(t)
                union |= t
        if union != rem:
            return -1, 0, []

        # 2. Subset dominance: keep only inclusion-maximal sets.
        ordered = sorted(trimmed, key=popcount, reverse=True)
        kept: List[int] = []
        for s in ordered:
            dominated = False
            for k in kept:
                if (s & k) == s:
                    dominated = True
                    break
            if not dominated:
                kept.append(s)

        # 3. Build element -> covering-sets bitmasks.
        m = len(kept)
        elem_bits: List[int] = []
        col_masks: List[int] = []
        tmp = rem
        while tmp:
            lsb = tmp & -tmp
            tmp ^= lsb
            cm = 0
            for i in range(m):
                if kept[i] & lsb:
                    cm |= 1 << i
            if cm == 0:
                return -1, 0, []
            elem_bits.append(lsb)
            col_masks.append(cm)

        # 4. Essential (forced) sets: any element covered by a single set.
        forced_mask = 0
        forced_cov = 0
        new_forced = 0
        for cm in col_masks:
            if (cm & (cm - 1)) == 0 and not (cm & forced_mask):
                forced_mask |= cm
                forced_cov |= kept[cm.bit_length() - 1]
                new_forced += 1

        if new_forced:
            forced += new_forced
            rem &= ~forced_cov
            sets = kept
            continue

        # 5. Element dominance: if col(u) is a subset of col(v), v is redundant.
        n_elem = len(elem_bits)
        idx_order = sorted(range(n_elem), key=lambda idx: popcount(col_masks[idx]))
        alive = [True] * n_elem
        removed_mask = 0
        for p in range(n_elem):
            i = idx_order[p]
            if not alive[i]:
                continue
            ci = col_masks[i]
            for q in range(p + 1, n_elem):
                j = idx_order[q]
                if alive[j] and (ci & col_masks[j]) == ci:
                    alive[j] = False
                    removed_mask |= elem_bits[j]

        if removed_mask:
            rem &= ~removed_mask
            sets = kept
            continue

        sets = kept
        break

    return forced, rem, sets


def _split_components(rem: int, sets: List[int]) -> List[Tuple[int, List[int]]]:
    """Split a reduced instance into independent connected components."""
    comp_list: List[Tuple[int, List[int]]] = []
    unvisited_elems = rem
    remaining_sets = sets

    while unvisited_elems:
        seed = unvisited_elems & -unvisited_elems
        unvisited_elems ^= seed
        comp_elems = seed
        frontier = seed
        comp_sets: List[int] = []

        while frontier:
            new_elems = 0
            still_remaining: List[int] = []
            for s in remaining_sets:
                if s & frontier:
                    comp_sets.append(s)
                    added = s & unvisited_elems
                    if added:
                        new_elems |= added
                        unvisited_elems ^= added
                else:
                    still_remaining.append(s)
            comp_elems |= new_elems
            frontier = new_elems
            remaining_sets = still_remaining

        if comp_sets:
            comp_list.append((comp_elems, comp_sets))
        else:
            return []

    return comp_list


def _prune_redundant(chosen: List[int], u_cnt: int) -> List[int]:
    """Drop redundant sets from a valid cover."""
    cnt = [0] * u_cnt
    for s in chosen:
        t = s
        while t:
            lsb = t & -t
            t ^= lsb
            cnt[lsb.bit_length() - 1] += 1
    res: List[int] = []
    for s in chosen:
        drop = True
        t = s
        while t:
            lsb = t & -t
            t ^= lsb
            if cnt[lsb.bit_length() - 1] < 2:
                drop = False
                break
        if drop:
            t = s
            while t:
                lsb = t & -t
                t ^= lsb
                cnt[lsb.bit_length() - 1] -= 1
        else:
            res.append(s)
    return res


def _try_2for1(chosen: List[int], sets: List[int], full: int) -> List[int]:
    """Locally improve a cover by replacing any pair of sets with a single set."""
    changed = True
    while changed:
        changed = False
        n = len(chosen)
        for i in range(n):
            for j in range(i + 1, n):
                rest = 0
                for k in range(n):
                    if k != i and k != j:
                        rest |= chosen[k]
                need = full & ~rest
                if not need:
                    chosen = [chosen[k] for k in range(n) if k != i and k != j]
                    changed = True
                    break
                for s in sets:
                    if (s & need) == need:
                        chosen = [chosen[k] for k in range(n) if k != i and k != j] + [s]
                        changed = True
                        break
                if changed:
                    break
            if changed:
                break
    return chosen


def _find_upper_bound(
    u_cnt: int, full: int, sets: List[int], lb: int, trials: int = 24
) -> int:
    """Fast deterministic multi-start greedy + redundancy pruning + 2-for-1 local search."""
    pop16 = _POP16
    use_32u = u_cnt <= 32

    def pc(x: int) -> int:
        if use_32u:
            return pop16[x & 0xFFFF] + pop16[x >> 16]
        return pop16[x & 0xFFFF] + pop16[(x >> 16) & 0xFFFF] + pop16[x >> 32]

    best = len(sets)

    # 1. Standard max-gain greedy.
    r = full
    cov: List[int] = []
    while r:
        best_s = 0
        best_g = 0
        for s in sets:
            g = pc(s & r)
            if g > best_g:
                best_g = g
                best_s = s
        if not best_g:
            return best
        r &= ~best_s
        cov.append(best_s)
    cov = _try_2for1(_prune_redundant(cov, u_cnt), sets, full)
    if len(cov) < best:
        best = len(cov)
        if best <= lb:
            return best

    # 2. Rarest-element max-gain greedy.
    r = full
    cov = []
    while r:
        best_lsb = 0
        min_deg = 10**9
        tmp = r
        while tmp:
            lsb = tmp & -tmp
            tmp ^= lsb
            deg = 0
            for s in sets:
                if s & lsb:
                    deg += 1
                    if deg >= min_deg:
                        break
            if deg < min_deg:
                min_deg = deg
                best_lsb = lsb
        best_s = 0
        best_g = 0
        for s in sets:
            if s & best_lsb:
                g = pc(s & r)
                if g > best_g:
                    best_g = g
                    best_s = s
        if not best_g:
            break
        r &= ~best_s
        cov.append(best_s)
    if not r:
        cov = _try_2for1(_prune_redundant(cov, u_cnt), sets, full)
        if len(cov) < best:
            best = len(cov)
            if best <= lb:
                return best

    if best <= lb + 1:
        return best

    # 3. Deterministic randomized greedy restarts (top-2/top-3 max gain) with pruning.
    rng = random.Random(0x5E7C0F)
    for tr in range(trials):
        r = full
        cov = []
        top_k = 2 if (tr & 1) == 0 else 3
        while r and len(cov) < best:
            # Track top gains quickly.
            cands = []
            for s in sets:
                g = pc(s & r)
                if g:
                    cands.append((g, s))
            if not cands:
                break
            cands.sort(key=itemgetter(0), reverse=True)
            k = top_k if top_k < len(cands) else len(cands)
            max_g = cands[0][0]
            # Restrict pool to near-maximum gain sets.
            pool_end = 1
            while pool_end < k and cands[pool_end][0] >= max_g - 1:
                pool_end += 1
            pick = cands[rng.randrange(pool_end)][1]
            r &= ~pick
            cov.append(pick)
        if not r and len(cov) <= best:
            cov = _prune_redundant(cov, u_cnt)
            if len(cov) < best:
                cov = _try_2for1(cov, sets, full)
                best = len(cov)
                if best <= lb:
                    return best
            elif len(cov) == best:
                cov = _try_2for1(cov, sets, full)
                if len(cov) < best:
                    best = len(cov)
                    if best <= lb:
                        return best

    return best


def _solve_component(rem: int, sets: List[int]) -> int:
    """Exact minimum set cover for a single reduced connected component."""
    if rem == 0:
        return 0

    pop16 = _POP16
    scale = _SCALE
    first_key = itemgetter(0)

    # Remap remaining element bits to compact 0..u_cnt-1 indices.
    remap: List[int] = []
    tmp = rem
    while tmp:
        lsb = tmp & -tmp
        tmp ^= lsb
        remap.append(lsb)
    u_cnt = len(remap)
    full = (1 << u_cnt) - 1

    compact_sets: List[int] = []
    for s in sets:
        ns = 0
        for ni, ob in enumerate(remap):
            if s & ob:
                ns |= 1 << ni
        if ns:
            if ns == full:
                return 1
            compact_sets.append(ns)

    use_32u = u_cnt <= 32
    if use_32u:
        compact_sets.sort(key=lambda x: pop16[x & 0xFFFF] + pop16[x >> 16], reverse=True)
    else:
        compact_sets.sort(
            key=lambda x: pop16[x & 0xFFFF] + pop16[(x >> 16) & 0xFFFF] + pop16[x >> 32],
            reverse=True,
        )

    m = len(compact_sets)
    inv_sets = [full ^ s for s in compact_sets]
    set_bits = [1 << i for i in range(m)]
    full_avail = (1 << m) - 1
    use_32m = m <= 32
    use_48m = m <= 48
    use_64m = m <= 64
    inv_div = [0] + [scale // d for d in range(1, u_cnt + 1)]

    col = [0] * u_cnt
    for i, s in enumerate(compact_sets):
        bit = 1 << i
        t = s
        while t:
            lsb = t & -t
            t ^= lsb
            col[lsb.bit_length() - 1] |= bit

    # Initial exact integer dual lower bound + size lower bound.
    if use_32u:
        sizes = [pop16[s & 0xFFFF] + pop16[s >> 16] for s in compact_sets]
    else:
        sizes = [
            pop16[s & 0xFFFF] + pop16[(s >> 16) & 0xFFFF] + pop16[s >> 32]
            for s in compact_sets
        ]

    acc = 0
    lb = 0
    for sz in sizes:
        acc += sz
        lb += 1
        if acc >= u_cnt:
            break

    unassigned = full
    ds = 0
    for idx, s in enumerate(compact_sets):
        hit = unassigned & s
        if hit:
            unassigned ^= hit
            if use_32u:
                hc = pop16[hit & 0xFFFF] + pop16[hit >> 16]
            else:
                hc = pop16[hit & 0xFFFF] + pop16[(hit >> 16) & 0xFFFF] + pop16[hit >> 32]
            ds += hc * inv_div[sizes[idx]]
            if not unassigned:
                break
    lb_dual = (ds + scale - 1) // scale
    if lb_dual > lb:
        lb = lb_dual
    if lb < 2:
        lb = 2

    ub = _find_upper_bound(u_cnt, full, compact_sets, lb)
    if ub <= lb:
        return ub

    def can_cover(r: int, avail: int, limit: int) -> bool:
        while True:
            # 1. Unit propagation (forced sets & zero-coverage check).
            while True:
                forced_mask = 0
                forced_cov = 0
                forced_cnt = 0
                min_deg = 10**9
                best_cu = 0
                el_ord: List[Tuple[int, int, int]] = []
                if use_32u:
                    r_cnt = pop16[r & 0xFFFF] + pop16[r >> 16]
                else:
                    r_cnt = pop16[r & 0xFFFF] + pop16[(r >> 16) & 0xFFFF] + pop16[r >> 32]

                t = r
                if use_32m:
                    while t:
                        lsb = t & -t
                        t ^= lsb
                        ui = lsb.bit_length() - 1
                        cu = col[ui] & avail
                        if not cu:
                            return False
                        if not (cu & (cu - 1)):
                            if not (cu & forced_mask):
                                forced_mask |= cu
                                forced_cov |= compact_sets[cu.bit_length() - 1]
                                forced_cnt += 1
                        elif not forced_cnt:
                            d = pop16[cu & 0xFFFF] + pop16[cu >> 16]
                            el_ord.append((d, ui, cu))
                            if d < min_deg:
                                min_deg = d
                                best_cu = cu
                elif use_48m:
                    while t:
                        lsb = t & -t
                        t ^= lsb
                        ui = lsb.bit_length() - 1
                        cu = col[ui] & avail
                        if not cu:
                            return False
                        if not (cu & (cu - 1)):
                            if not (cu & forced_mask):
                                forced_mask |= cu
                                forced_cov |= compact_sets[cu.bit_length() - 1]
                                forced_cnt += 1
                        elif not forced_cnt:
                            d = (
                                pop16[cu & 0xFFFF]
                                + pop16[(cu >> 16) & 0xFFFF]
                                + pop16[cu >> 32]
                            )
                            el_ord.append((d, ui, cu))
                            if d < min_deg:
                                min_deg = d
                                best_cu = cu
                elif use_64m:
                    while t:
                        lsb = t & -t
                        t ^= lsb
                        ui = lsb.bit_length() - 1
                        cu = col[ui] & avail
                        if not cu:
                            return False
                        if not (cu & (cu - 1)):
                            if not (cu & forced_mask):
                                forced_mask |= cu
                                forced_cov |= compact_sets[cu.bit_length() - 1]
                                forced_cnt += 1
                        elif not forced_cnt:
                            d = (
                                pop16[cu & 0xFFFF]
                                + pop16[(cu >> 16) & 0xFFFF]
                                + pop16[(cu >> 32) & 0xFFFF]
                                + pop16[cu >> 48]
                            )
                            el_ord.append((d, ui, cu))
                            if d < min_deg:
                                min_deg = d
                                best_cu = cu
                else:
                    while t:
                        lsb = t & -t
                        t ^= lsb
                        ui = lsb.bit_length() - 1
                        cu = col[ui] & avail
                        if not cu:
                            return False
                        if not (cu & (cu - 1)):
                            if not (cu & forced_mask):
                                forced_mask |= cu
                                forced_cov |= compact_sets[cu.bit_length() - 1]
                                forced_cnt += 1
                        elif not forced_cnt:
                            d = bin(cu).count("1")
                            el_ord.append((d, ui, cu))
                            if d < min_deg:
                                min_deg = d
                                best_cu = cu

                if forced_cnt:
                    r &= ~forced_cov
                    avail &= ~forced_mask
                    limit -= forced_cnt
                    if not r:
                        return limit >= 0
                    if limit <= 0:
                        return False
                    continue
                break

            # 2. Exact fast paths for limit == 1 and limit == 2.
            if limit == 1:
                a = best_cu
                while a:
                    lsb = a & -a
                    a ^= lsb
                    if not (r & inv_sets[lsb.bit_length() - 1]):
                        return True
                return False

            if limit == 2:
                cands = []
                a = best_cu
                if use_32u:
                    while a:
                        lsb = a & -a
                        a ^= lsb
                        si = lsb.bit_length() - 1
                        ms = compact_sets[si] & r
                        cands.append((pop16[ms & 0xFFFF] + pop16[ms >> 16], si))
                else:
                    while a:
                        lsb = a & -a
                        a ^= lsb
                        si = lsb.bit_length() - 1
                        ms = compact_sets[si] & r
                        cands.append(
                            (
                                pop16[ms & 0xFFFF]
                                + pop16[(ms >> 16) & 0xFFFF]
                                + pop16[ms >> 32],
                                si,
                            )
                        )
                cands.sort(key=first_key, reverse=True)
                cur_avail = avail
                for g, si in cands:
                    if g == r_cnt:
                        return True
                    r2 = r & inv_sets[si]
                    cur_avail ^= set_bits[si]
                    u2 = (r2 & -r2).bit_length() - 1
                    a2 = col[u2] & cur_avail
                    while a2:
                        lsb2 = a2 & -a2
                        a2 ^= lsb2
                        if not (r2 & inv_sets[lsb2.bit_length() - 1]):
                            return True
                return False

            # 3. Compute effective sizes + masked sets once, drop useless sets.
            eff_list: List[Tuple[int, int, int]] = []
            new_avail = 0
            a = avail
            if use_32u:
                while a:
                    lsb = a & -a
                    a ^= lsb
                    si = lsb.bit_length() - 1
                    ms = compact_sets[si] & r
                    if ms:
                        e = pop16[ms & 0xFFFF] + pop16[ms >> 16]
                        if e == r_cnt:
                            return True
                        eff_list.append((e, si, ms))
                        new_avail |= lsb
            else:
                while a:
                    lsb = a & -a
                    a ^= lsb
                    si = lsb.bit_length() - 1
                    ms = compact_sets[si] & r
                    if ms:
                        e = (
                            pop16[ms & 0xFFFF]
                            + pop16[(ms >> 16) & 0xFFFF]
                            + pop16[ms >> 32]
                        )
                        if e == r_cnt:
                            return True
                        eff_list.append((e, si, ms))
                        new_avail |= lsb

            avail = new_avail
            n_eff = len(eff_list)
            if n_eff <= limit:
                if not n_eff:
                    return False
                union_all = 0
                for _, _, ms in eff_list:
                    union_all |= ms
                return union_all == r

            eff_list.sort(key=first_key, reverse=True)
            if eff_list[0][0] * limit < r_cnt:
                return False
            total_top = 0
            for i in range(limit):
                total_top += eff_list[i][0]
                if total_top >= r_cnt:
                    break
            if total_top < r_cnt:
                return False

            # 4. Exact scaled-integer dual LP lower bound: y_u = floor(SCALE / max_eff(u)).
            lim_scaled = limit * scale
            y_arr = [0] * u_cnt
            unassigned = r
            dual_sum = 0
            for e, _, ms in eff_list:
                hit = unassigned & ms
                if hit:
                    unassigned ^= hit
                    yv = inv_div[e]
                    t = hit
                    while t:
                        lsb = t & -t
                        t ^= lsb
                        y_arr[lsb.bit_length() - 1] = yv
                        dual_sum += yv
                    if dual_sum > lim_scaled:
                        return False
                    if not unassigned:
                        break

            # 5. Compute exact dual slacks and run 1 pass of greedy dual ascent (ascending deg).
            slacks = [0] * m
            for _, si, ms in eff_list:
                sv = scale
                t = ms
                while t:
                    lsb = t & -t
                    t ^= lsb
                    sv -= y_arr[lsb.bit_length() - 1]
                slacks[si] = sv

            el_ord.sort(key=first_key)
            for _, ui, cu in el_ord:
                cu &= avail
                min_s = scale
                a = cu
                while a:
                    lsb = a & -a
                    a ^= lsb
                    sv = slacks[lsb.bit_length() - 1]
                    if sv == 0:
                        min_s = 0
                        break
                    if sv < min_s:
                        min_s = sv
                if min_s:
                    dual_sum += min_s
                    if dual_sum > lim_scaled:
                        return False
                    y_arr[ui] += min_s
                    a = cu
                    while a:
                        lsb = a & -a
                        a ^= lsb
                        slacks[lsb.bit_length() - 1] -= min_s

            # 6. Exact reduced-cost variable fixing: drop sets with slack > (limit - dual_sum).
            delta = lim_scaled - dual_sum
            fixed_out = 0
            for _, si, _ in eff_list:
                if slacks[si] > delta:
                    fixed_out |= set_bits[si]
            if fixed_out:
                avail &= ~fixed_out
                continue

            break

        # 7. Branch on MRV element ordered by descending effective coverage,
        #    applying exact dual overlap fixing to each child's available sets.
        cur_avail = avail
        next_limit = limit - 1
        for _, si, ms in eff_list:
            sb = set_bits[si]
            if sb & best_cu:
                cur_avail ^= sb
                child_avail = cur_avail
                delta_si = delta - slacks[si]
                t = ms
                forbid = 0
                while t:
                    lsb = t & -t
                    t ^= lsb
                    ui = lsb.bit_length() - 1
                    if y_arr[ui] > delta_si:
                        forbid |= col[ui]
                child_avail &= ~forbid
                if child_avail:
                    a2 = child_avail
                    more_forbid = 0
                    while a2:
                        lsb2 = a2 & -a2
                        a2 ^= lsb2
                        sj = lsb2.bit_length() - 1
                        if slacks[sj] > delta_si:
                            more_forbid |= lsb2
                        else:
                            ov = ms & compact_sets[sj]
                            if ov:
                                cost = slacks[sj]
                                t2 = ov
                                while t2:
                                    lsb3 = t2 & -t2
                                    t2 ^= lsb3
                                    cost += y_arr[lsb3.bit_length() - 1]
                                if cost > delta_si:
                                    more_forbid |= lsb2
                    child_avail &= ~more_forbid
                if can_cover(r & inv_sets[si], child_avail, next_limit):
                    return True

        return False

    for target in range(lb, ub):
        if can_cover(full, full_avail, target):
            return target
    return ub


def solve_instance(u: int, subsets: List[int]) -> int:
    full = (1 << u) - 1
    forced, rem, reduced = _reduce(full, subsets)
    if forced == -1:
        return -1
    if rem == 0:
        return forced

    comps = _split_components(rem, reduced)
    if not comps:
        return -1

    total = forced
    for comp_rem, comp_sets in comps:
        sub_forced, sub_rem, sub_sets = _reduce(comp_rem, comp_sets)
        if sub_forced == -1:
            return -1
        total += sub_forced
        if sub_rem:
            total += _solve_component(sub_rem, sub_sets)
    return total


def solve_text(text: str) -> str:
    data = text.split()
    if not data:
        return ""
    it = iter(data)
    t = int(next(it))
    out: List[str] = []

    for _ in range(t):
        u = int(next(it))
        m = int(next(it))
        subsets: List[int] = []
        for _ in range(m):
            k = int(next(it))
            mask = 0
            for _ in range(k):
                mask |= 1 << int(next(it))
            if mask:
                subsets.append(mask)
        out.append(str(solve_instance(u, subsets)))

    return "\n".join(out) + "\n"


def run_main(input_dir: Path = Path("/input"), output_dir: Path = Path("/output")) -> None:
    if input_dir.is_dir():
        in_files = sorted(
            p for p in input_dir.iterdir() if p.is_file() and p.suffix == ".in"
        )
        if in_files:
            output_dir.mkdir(parents=True, exist_ok=True)
            for in_file in in_files:
                result = solve_text(in_file.read_text(encoding="utf-8"))
                out_file = output_dir / f"{in_file.stem}.out"
                out_file.write_text(result, encoding="utf-8")
            return

    result = solve_text(sys.stdin.read())
    if result:
        sys.stdout.write(result)


def main() -> None:
    run_main()


if __name__ == "__main__":
    main()
