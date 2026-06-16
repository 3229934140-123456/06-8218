"""
基于行的三方合并引擎
====================

核心算法 (Ancestor-Line State Mapping):
----------------------------------------
1. 对每个分支 diff 脚本做预处理：
   - 构建 per_a_line_mod[a] = (type, content)
     type ∈ {KEEP, DELETE, REPLACE}
   - 构建 per_a_insert[pos] = 插入在 pos 位置（行前）的内容列表

2. 遍历祖先从 a=0 到 n_a，对每个位置：
   a) 先处理该位置的双方插入
   b) 再处理第 a 行本身（如果 a < n_a）

3. 判定逻辑：
   - 双方 KEEP → 上下文
   - 一方 REPLACE/DELETE，另一方 KEEP → 采纳修改方
   - 双方 DELETE → 都删，跳过
   - 双方修改（同内容）→ 等价修改，采纳
   - 双方修改（不同内容）→ 冲突区域扩展
   - 一方 DELETE 另一方 REPLACE → 删改冲突

4. 冲突最小化：
   - 收集连续的"冲突行"作为一个冲突候选区域
   - 区域内用 LCS 对齐双方文本 + 祖先
   - 真正相同的行作为上下文剥离出来
   - 多个不相连的小冲突分别标记
"""

from typing import List, Tuple, Optional, Dict, Any
from enum import Enum
from dataclasses import dataclass, field


class OpType(Enum):
    EQUAL = 0
    INSERT = 1
    DELETE = 2


@dataclass
class DiffOp:
    op: OpType
    a_start: int
    a_end: int
    b_start: int
    b_end: int

    def __repr__(self):
        return f"DiffOp({self.op.name}, a=[{self.a_start},{self.a_end}), b=[{self.b_start},{self.b_end}))"


class LineModType(Enum):
    KEEP = 0
    DELETE = 1
    REPLACE = 2


@dataclass
class LineMod:
    type: LineModType
    content: List[str] = field(default_factory=list)


@dataclass
class MergeChunk:
    kind: str
    content: List[str]

    def __repr__(self):
        return f"Chunk({self.kind}, {len(self.content)} lines)"


def _build_diff_from_edit_script(
    a: List[str], b: List[str], path: List[Tuple[int, int, str]]
) -> List[DiffOp]:
    ops: List[DiffOp] = []
    i = j = 0
    path_idx = 0
    while i < len(a) or j < len(b):
        if path_idx < len(path) and path[path_idx][0] == i and path[path_idx][1] == j:
            _, _, kind = path[path_idx]
            if kind == "equal":
                a0, b0 = i, j
                while (
                    path_idx < len(path)
                    and path[path_idx][0] == i
                    and path[path_idx][1] == j
                    and path[path_idx][2] == "equal"
                ):
                    i += 1; j += 1; path_idx += 1
                ops.append(DiffOp(OpType.EQUAL, a0, i, b0, j))
            elif kind == "delete":
                a0 = i
                while (
                    path_idx < len(path)
                    and path[path_idx][0] == i
                    and path[path_idx][1] == j
                    and path[path_idx][2] == "delete"
                ):
                    i += 1; path_idx += 1
                ops.append(DiffOp(OpType.DELETE, a0, i, j, j))
            elif kind == "insert":
                b0 = j
                while (
                    path_idx < len(path)
                    and path[path_idx][0] == i
                    and path[path_idx][1] == j
                    and path[path_idx][2] == "insert"
                ):
                    j += 1; path_idx += 1
                ops.append(DiffOp(OpType.INSERT, i, i, b0, j))
        else:
            ops.append(DiffOp(OpType.EQUAL, i, len(a), j, len(b)))
            i = len(a); j = len(b)
    return ops


def myers_diff(a: List[str], b: List[str]) -> List[DiffOp]:
    """Myers diff 算法：在编辑图上找最短路径"""
    n, m = len(a), len(b)
    if n == 0 and m == 0: return []
    if n == 0: return [DiffOp(OpType.INSERT, 0, 0, 0, m)]
    if m == 0: return [DiffOp(OpType.DELETE, 0, n, 0, 0)]

    max_d = n + m
    v: Dict[int, int] = {1: 0}
    trace: List[Dict[int, int]] = []
    final_d = -1
    final_k = 0

    for d in range(max_d + 1):
        trace.append(dict(v))
        for k in range(-d, d + 1, 2):
            if k == -d or (k != d and v.get(k - 1, -1) < v.get(k + 1, -1)):
                x = v.get(k + 1, 0)
            else:
                x = v.get(k - 1, 0) + 1
            y = x - k
            while x < n and y < m and a[x] == b[y]:
                x += 1; y += 1
            v[k] = x
            if x >= n and y >= m:
                final_d, final_k = d, k
                d = max_d + 1
                break
        if final_d >= 0:
            break

    path: List[Tuple[int, int, str]] = []
    x, y = n, m
    for d in range(final_d, 0, -1):
        v_prev = trace[d]
        k = x - y
        if k == -d or (k != d and v_prev.get(k - 1, -1) < v_prev.get(k + 1, -1)):
            prev_k = k + 1
        else:
            prev_k = k - 1
        prev_x = v_prev.get(prev_k, 0)
        prev_y = prev_x - prev_k
        while x > prev_x and y > prev_y:
            path.append((x - 1, y - 1, "equal"))
            x -= 1; y -= 1
        if d > 0:
            if x == prev_x:
                path.append((x, y - 1, "insert")); y -= 1
            else:
                path.append((x - 1, y, "delete")); x -= 1
    while x > 0 and y > 0 and a[x - 1] == b[y - 1]:
        path.append((x - 1, y - 1, "equal")); x -= 1; y -= 1
    while x > 0:
        path.append((x - 1, y, "delete")); x -= 1
    while y > 0:
        path.append((x, y - 1, "insert")); y -= 1
    path.reverse()
    return _build_diff_from_edit_script(a, b, path)


def _analyze_diff(
    ops: List[DiffOp], target: List[str], n_a: int
) -> Tuple[List[LineMod], List[List[str]]]:
    """
    将 diff 脚本转换为逐行修改表 + 插入表。
    Myers diff 可能把修改分解为:
      - DELETE(a=[s,e)) + INSERT(a=[s,s))   (原地替换)
      - DELETE(a=[s,e)) + INSERT(a=[e,e))   (先删后插)
      - INSERT(a=[s,s)) + DELETE(a=[s,e))   (先插后删)
    我们将这些组合都视为 REPLACE。
    """
    mods: List[LineMod] = [LineMod(LineModType.KEEP) for _ in range(n_a)]
    inserts: List[List[str]] = [[] for _ in range(n_a + 1)]

    k = 0
    while k < len(ops):
        op = ops[k]
        if op.op == OpType.EQUAL:
            k += 1
            continue

        if op.op == OpType.INSERT:
            a_ins_pos = op.a_start
            repl_content = target[op.b_start : op.b_end]
            kk = k + 1
            if kk < len(ops) and ops[kk].op == OpType.DELETE and ops[kk].a_start == a_ins_pos:
                del_op = ops[kk]
                a_s, a_e = del_op.a_start, del_op.a_end
                mods[a_s] = LineMod(LineModType.REPLACE, repl_content)
                mods[a_s]._span = a_e - a_s
                for a_line in range(a_s + 1, a_e):
                    mods[a_line] = LineMod(LineModType.REPLACE, [])
                    mods[a_line]._span = 0
                k = kk + 1
                continue
            inserts[a_ins_pos].extend(repl_content)
            k += 1
            continue

        if op.op == OpType.DELETE:
            a_s, a_e = op.a_start, op.a_end
            repl_content: List[str] = []
            kk = k + 1
            if kk < len(ops) and ops[kk].op == OpType.INSERT:
                ins_op = ops[kk]
                if ins_op.a_start == a_s or ins_op.a_start == a_e:
                    repl_content = target[ins_op.b_start : ins_op.b_end]
                    k = kk
            if repl_content:
                mods[a_s] = LineMod(LineModType.REPLACE, repl_content)
                mods[a_s]._span = a_e - a_s
                for a_line in range(a_s + 1, a_e):
                    mods[a_line] = LineMod(LineModType.REPLACE, [])
                    mods[a_line]._span = 0
            else:
                mods[a_s] = LineMod(LineModType.DELETE, [])
                mods[a_s]._span = a_e - a_s
                for a_line in range(a_s + 1, a_e):
                    mods[a_line] = LineMod(LineModType.DELETE, [])
                    mods[a_line]._span = 0
            k += 1
            continue
        k += 1

    return mods, inserts


def _expand_span(mods: List[LineMod], n_a: int) -> List[Tuple[LineModType, int, int, List[str]]]:
    """
    把 per-line mods 展开为合并用的块列表。
    返回 [(type, a_start, a_end, content), ...]
    """
    blocks: List[Tuple[LineModType, int, int, List[str]]] = []
    a = 0
    while a < n_a:
        m = mods[a]
        span = getattr(m, "_span", 1)
        span = max(span, 1)
        end = min(a + span, n_a)
        if m.type == LineModType.KEEP:
            start = a
            while end < n_a and mods[end].type == LineModType.KEEP:
                end += 1
            blocks.append((LineModType.KEEP, start, end, []))
        else:
            blocks.append((m.type, a, end, m.content[:]))
        a = end
    return blocks


def _lcs_matrix(a: List[str], b: List[str]) -> List[List[int]]:
    n, m = len(a), len(b)
    dp = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            if a[i - 1] == b[j - 1]:
                dp[i][j] = dp[i - 1][j - 1] + 1
            else:
                dp[i][j] = max(dp[i - 1][j], dp[i][j - 1])
    return dp


def _lcs_backtrack(dp: List[List[int]], a: List[str], b: List[str]) -> set:
    i, j = len(a), len(b)
    result = set()
    while i > 0 and j > 0:
        if a[i - 1] == b[j - 1]:
            result.add((i - 1, j - 1))
            i -= 1; j -= 1
        elif dp[i - 1][j] >= dp[i][j - 1]:
            i -= 1
        else:
            j -= 1
    return result


def _minimize_conflict(
    ancestor_lines: List[str],
    ours_lines: List[str],
    theirs_lines: List[str],
) -> List[MergeChunk]:
    """
    冲突最小化：在粗判定的冲突区域内精细对齐，只标记真正不同的行。
    """
    if ours_lines == theirs_lines:
        return [MergeChunk("context", ours_lines)] if ours_lines else []
    if not ancestor_lines and not ours_lines and not theirs_lines:
        return []
    if not ancestor_lines:
        if not ours_lines:
            return [MergeChunk("theirs", theirs_lines)]
        if not theirs_lines:
            return [MergeChunk("ours", ours_lines)]

    result: List[MergeChunk] = []
    pc_o: List[str] = []
    pc_t: List[str] = []
    pctx: List[str] = []

    def flush_c():
        nonlocal pc_o, pc_t
        if pc_o or pc_t:
            ch = MergeChunk("conflict", pc_o[:])
            ch.theirs = pc_t[:]
            result.append(ch)
            pc_o, pc_t = [], []

    def flush_ctx():
        nonlocal pctx
        if pctx:
            result.append(MergeChunk("context", pctx[:]))
            pctx = []

    n_anc, n_our, n_the = len(ancestor_lines), len(ours_lines), len(theirs_lines)
    map_ao = _lcs_backtrack(_lcs_matrix(ancestor_lines, ours_lines), ancestor_lines, ours_lines)
    map_at = _lcs_backtrack(_lcs_matrix(ancestor_lines, theirs_lines), ancestor_lines, theirs_lines)

    ai = oi = ti = 0
    while ai < n_anc or oi < n_our or ti < n_the:
        in_ao = ai < n_anc and oi < n_our and (ai, oi) in map_ao
        in_at = ai < n_anc and ti < n_the and (ai, ti) in map_at

        if in_ao and in_at:
            ol, tl = ours_lines[oi], theirs_lines[ti]
            if ol == tl:
                flush_c(); pctx.append(ol)
            else:
                flush_ctx(); pc_o.append(ol); pc_t.append(tl)
            ai += 1; oi += 1; ti += 1; continue

        if in_ao:
            ol = ours_lines[oi]
            if ti < n_the:
                tl = theirs_lines[ti]
                if ol == tl:
                    flush_c(); pctx.append(ol); ai += 1; oi += 1; ti += 1; continue
                else:
                    flush_ctx(); pc_o.append(ol); pc_t.append(tl); ai += 1; oi += 1; ti += 1; continue
            else:
                flush_ctx(); pc_o.append(ol); ai += 1; oi += 1; continue

        if in_at:
            tl = theirs_lines[ti]
            if oi < n_our:
                ol = ours_lines[oi]
                if ol == tl:
                    flush_c(); pctx.append(ol); ai += 1; oi += 1; ti += 1; continue
                else:
                    flush_ctx(); pc_o.append(ol); pc_t.append(tl); ai += 1; oi += 1; ti += 1; continue
            else:
                flush_ctx(); pc_t.append(tl); ai += 1; ti += 1; continue

        if ai < n_anc and not in_ao and not in_at:
            al = ancestor_lines[ai]
            if oi < n_our and ti < n_the:
                ol, tl = ours_lines[oi], theirs_lines[ti]
                if ol == tl:
                    flush_c(); pctx.append(ol); ai += 1; oi += 1; ti += 1
                elif ol == al:
                    flush_c(); pctx.append(tl); ai += 1; oi += 1; ti += 1
                elif tl == al:
                    flush_c(); pctx.append(ol); ai += 1; oi += 1; ti += 1
                else:
                    flush_ctx(); pc_o.append(ol); pc_t.append(tl); ai += 1; oi += 1; ti += 1
            elif oi < n_our:
                ol = ours_lines[oi]
                if ol == al:
                    flush_c(); ai += 1; oi += 1
                else:
                    flush_ctx(); pc_o.append(ol); ai += 1; oi += 1
            elif ti < n_the:
                tl = theirs_lines[ti]
                if tl == al:
                    flush_c(); ai += 1; ti += 1
                else:
                    flush_ctx(); pc_t.append(tl); ai += 1; ti += 1
            else:
                ai += 1
            continue

        if ai >= n_anc:
            if oi < n_our and ti < n_the:
                ol, tl = ours_lines[oi], theirs_lines[ti]
                if ol == tl:
                    flush_c(); pctx.append(ol)
                else:
                    flush_ctx(); pc_o.append(ol); pc_t.append(tl)
                oi += 1; ti += 1
            elif oi < n_our:
                ol = ours_lines[oi]
                if pc_o or pc_t:
                    pc_o.append(ol)
                else:
                    flush_ctx(); result.append(MergeChunk("ours", [ol]))
                oi += 1
            elif ti < n_the:
                tl = theirs_lines[ti]
                if pc_o or pc_t:
                    pc_t.append(tl)
                else:
                    flush_ctx(); result.append(MergeChunk("theirs", [tl]))
                ti += 1
            continue

    flush_ctx(); flush_c()
    return result


def three_way_merge(
    ancestor: List[str],
    ours: List[str],
    theirs: List[str],
    marker_ours: str = "<<<<<<< HEAD",
    marker_mid: str = "=======",
    marker_theirs: str = ">>>>>>> MERGE_HEAD",
) -> Tuple[List[str], List[Tuple[int, int]]]:
    """
    三方合并主函数（两阶段算法）：
    阶段1: 逐祖先行扫描，计算每一行的冲突标志（conflict_flag[a]）
    阶段2: 合并相邻冲突行成冲突块，然后按块输出（非冲突块直接合并，冲突块精细对齐最小化）
    """
    n_a = len(ancestor)

    if n_a == 0:
        if ours == theirs:
            return ours[:], []
        if not ours:
            return theirs[:], []
        if not theirs:
            return ours[:], []
        ch = MergeChunk("conflict", ours[:])
        ch.theirs = theirs[:]
        result: List[str] = []
        result.append(marker_ours)
        result.extend(ours)
        result.append(marker_mid)
        result.extend(theirs)
        result.append(marker_theirs)
        return result, [(0, len(result))]

    ops_o = myers_diff(ancestor, ours)
    ops_t = myers_diff(ancestor, theirs)

    mods_o, inserts_o = _analyze_diff(ops_o, ours, n_a)
    mods_t, inserts_t = _analyze_diff(ops_t, theirs, n_a)

    def is_span_start(mods, idx):
        span = getattr(mods[idx], "_span", 1)
        return span != 0

    def get_span_range(mods, idx):
        i = idx
        while i > 0 and not is_span_start(mods, i):
            i -= 1
        start = i
        span = getattr(mods[start], "_span", 1)
        if span <= 0:
            span = 1
        return start, start + span

    def effective_type(mods, idx):
        i = idx
        while i > 0 and not is_span_start(mods, i):
            i -= 1
        return mods[i].type

    def effective_content(mods, idx):
        i = idx
        while i > 0 and not is_span_start(mods, i):
            i -= 1
        return mods[i].content

    # ===== 阶段1: 计算每一行的冲突标记 =====
    # line_flags[n_a]: 每一行是否属于冲突（行级）
    # insert_flags[n_a+1]: 每个插入位置是否冲突（插入级）
    line_flags = [False] * n_a
    insert_flags = [False] * (n_a + 1)

    for a in range(n_a):
        ot = effective_type(mods_o, a)
        tt = effective_type(mods_t, a)

        if ot == LineModType.KEEP and tt == LineModType.KEEP:
            continue
        if ot == LineModType.KEEP or tt == LineModType.KEEP:
            continue
        if ot == LineModType.DELETE and tt == LineModType.DELETE:
            continue

        o_cont: List[str] = []
        t_cont: List[str] = []
        if ot == LineModType.DELETE:
            o_cont = []
        elif ot == LineModType.REPLACE:
            o_cont = effective_content(mods_o, a)
        else:
            _, end_o = get_span_range(mods_o, a)
            o_cont = ancestor[a : end_o]
        if tt == LineModType.DELETE:
            t_cont = []
        elif tt == LineModType.REPLACE:
            t_cont = effective_content(mods_t, a)
        else:
            _, end_t = get_span_range(mods_t, a)
            t_cont = ancestor[a : end_t]
        if o_cont != t_cont:
            line_flags[a] = True

    for p in range(n_a + 1):
        io = inserts_o[p]
        it = inserts_t[p]
        if io and it and io != it:
            insert_flags[p] = True

    # 两阶段块划分:
    # 冲突块和非冲突块（相邻冲突之间有少量间隔<1行的也合并）
    blocks = []

    class BlockBuilder:
        def __init__(self):
            self.i = 0

        def build(self):
            while self.i <= n_a:
                c = self._peek_conflict(self.i)
                if c:
                    s = self.i
                    e = self._expand_conflict_end(s)
                    blocks.append(("conflict", s, e))
                    self.i = e
                else:
                    s = self.i
                    e = self._expand_normal_end(s)
                    blocks.append(("normal", s, e))
                    self.i = e

        def _peek_conflict(self, idx):
            if idx < n_a and line_flags[idx]:
                return True
            if idx <= n_a and insert_flags[idx]:
                return True
            return False

        def _expand_conflict_end(self, start):
            p = start
            gap = 0
            while p < n_a:
                cur_c = self._peek_conflict(p)
                nxt_c = (p + 1 <= n_a) and self._peek_conflict(p + 1)
                if cur_c:
                    gap = 0
                    p += 1
                    continue
                if nxt_c:
                    if gap < 1:
                        p += 1
                        gap += 1
                        continue
                    break
                break
            if p <= n_a and insert_flags[p]:
                p += 1
            return p

        def _expand_normal_end(self, start):
            p = start
            if p >= n_a:
                return p + 1
            while p < n_a and not self._peek_conflict(p):
                p += 1
            # 如果已经走到 n_a，再多走一步以便尾部 insert@n_a 也被这个 block 处理
            if p >= n_a:
                return p + 1
            return p

    BlockBuilder().build()

    # ===== 阶段2: 按块输出 =====
    chunks: List[MergeChunk] = []

    def apply_normal_block(start_a, end_a):
        """处理 [start_a, min(end_a, n_a)) 范围的非冲突合并。
        插入位置: start_a, start_a+1, ..., min(end_a, n_a)
        """
        real_end_a = min(end_a, n_a)
        # 遍历插入位置 start_a ... real_end_a
        for p in range(start_a, real_end_a + 1):
            io = inserts_o[p] if p <= n_a else []
            it = inserts_t[p] if p <= n_a else []
            if io == it:
                if io:
                    chunks.append(MergeChunk("context", io[:]))
            elif not io:
                if it:
                    chunks.append(MergeChunk("theirs", it[:]))
            elif not it:
                chunks.append(MergeChunk("ours", io[:]))
            else:
                chunks.append(MergeChunk("context", io[:]))

            if p >= real_end_a:
                break

            mo = mods_o[p]
            mt = mods_t[p]
            ot = effective_type(mods_o, p)
            tt = effective_type(mods_t, p)
            start_o_p, _ = get_span_range(mods_o, p)
            start_t_p, _ = get_span_range(mods_t, p)
            is_os = (start_o_p == p)
            is_ts = (start_t_p == p)

            if ot == LineModType.KEEP and tt == LineModType.KEEP:
                chunks.append(MergeChunk("context", [ancestor[p]]))
            elif tt == LineModType.KEEP:
                if is_os:
                    if ot == LineModType.DELETE:
                        pass
                    elif ot == LineModType.REPLACE:
                        chunks.append(MergeChunk("ours", mo.content[:]))
            elif ot == LineModType.KEEP:
                if is_ts:
                    if tt == LineModType.DELETE:
                        pass
                    elif tt == LineModType.REPLACE:
                        chunks.append(MergeChunk("theirs", mt.content[:]))
            elif ot == LineModType.DELETE and tt == LineModType.DELETE:
                pass
            else:
                o_cmp: List[str] = []
                t_cmp: List[str] = []
                if ot == LineModType.DELETE:
                    o_cmp = []
                elif ot == LineModType.REPLACE and is_os:
                    o_cmp = mo.content[:]
                if tt == LineModType.DELETE:
                    t_cmp = []
                elif tt == LineModType.REPLACE and is_ts:
                    t_cmp = mt.content[:]
                if is_os and is_ts and o_cmp == t_cmp:
                    if o_cmp:
                        chunks.append(MergeChunk("context", o_cmp))

    def flush_conflict_region(c_start_a, c_end_a):
        """完整重放 [c_start_a, c_end_a) 范围内我们/他们的所有修改，
        包括 c_start_a..c_end_a 位置的插入。
        """
        anc_region: List[str] = []
        our_region: List[str] = []
        their_region: List[str] = []

        # 遍历从 c_start_a 到 c_end_a
        p = c_start_a
        while p <= c_end_a:
            # 先处理位置 p 的插入
            io = inserts_o[p] if p <= n_a else []
            it = inserts_t[p] if p <= n_a else []
            our_region.extend(io)
            their_region.extend(it)

            if p >= c_end_a:
                break

            # 处理祖先行 p
            mo = mods_o[p]
            mt = mods_t[p]
            start_o_p, end_o_p = get_span_range(mods_o, p)
            start_t_p, end_t_p = get_span_range(mods_t, p)
            is_os = (start_o_p == p)
            is_ts = (start_t_p == p)
            ot = mods_o[start_o_p].type
            tt = mods_t[start_t_p].type

            # 祖先行总是 anc_region 追加当前行
            anc_region.append(ancestor[p])

            if is_os:
                if ot == LineModType.KEEP:
                    our_region.append(ancestor[p])
                elif ot == LineModType.DELETE:
                    pass
                else:  # REPLACE
                    our_region.extend(mods_o[start_o_p].content)
            if is_ts:
                if tt == LineModType.KEEP:
                    their_region.append(ancestor[p])
                elif tt == LineModType.DELETE:
                    pass
                else:  # REPLACE
                    their_region.extend(mods_t[start_t_p].content)
            p += 1

        sub = _minimize_conflict(anc_region, our_region, their_region)
        chunks.extend(sub)

    for blk in blocks:
        kind = blk[0]
        if kind == "normal":
            _, s, e = blk
            if s < e or (s == e and s <= n_a):
                apply_normal_block(s, e)
        else:
            _, s, e = blk
            flush_conflict_region(s, e)

    result_lines: List[str] = []
    conflict_ranges: List[Tuple[int, int]] = []
    for ch in chunks:
        if ch.kind == "context":
            result_lines.extend(ch.content)
        elif ch.kind in ("ours", "theirs"):
            result_lines.extend(ch.content)
        elif ch.kind == "conflict":
            s = len(result_lines)
            result_lines.append(marker_ours)
            result_lines.extend(ch.content)
            result_lines.append(marker_mid)
            tp = getattr(ch, "theirs", [])
            result_lines.extend(tp)
            result_lines.append(marker_theirs)
            e = len(result_lines)
            conflict_ranges.append((s, e))

    return result_lines, conflict_ranges


def format_merge_result(
    result_lines: List[str], conflict_ranges: List[Tuple[int, int]]
) -> str:
    output = []
    for idx, line in enumerate(result_lines):
        in_c = any(s <= idx < e for s, e in conflict_ranges)
        output.append(f"{'!' if in_c else ' '}{idx+1:4d}: {line}")
    return "\n".join(output)
