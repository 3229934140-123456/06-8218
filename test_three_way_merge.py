"""
三方合并引擎测试用例
====================

覆盖以下场景:
1. 无修改 - 原样返回
2. 只有一方修改 - 自动采纳
3. 双方修改不重叠区域 - 自动合并
4. 双方修改同一行(不同内容) - 冲突
5. 双方修改同一行(相同内容) - 自动合并 (等价修改)
6. 相邻修改 - 冲突
7. 一方删除,一方未动 - 自动采纳删除
8. 双方都删除同一段 - 自动合并
9. 一方删除,另一方修改同一区域 - 删改冲突
10. 双方都在同一位置插入(不同内容) - 冲突
11. 双方都在同一位置插入(相同内容) - 自动合并
12. 复杂混合场景 - 多段冲突与非冲突混合
13. 冲突最小化 - 大段重叠但只有局部真正冲突
14. 开头/结尾修改
15. 空文件处理
16. Myers diff 基本正确性验证
"""

import sys
import os
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from three_way_merge import (
    three_way_merge,
    myers_diff,
    OpType,
    DiffOp,
    format_merge_result,
)


def lines(*args):
    return list(args)


def join(lst):
    return "\n".join(lst)


def find_conflict_blocks(result):
    """解析合并结果，提取冲突块。返回 [(ours_lines, theirs_lines), ...]"""
    blocks = []
    i = 0
    while i < len(result):
        if result[i].startswith("<<<<<<<"):
            start = i
            mid = None
            end = None
            j = i + 1
            while j < len(result):
                if result[j].startswith("======="):
                    mid = j
                if result[j].startswith(">>>>>>>"):
                    end = j
                    break
                j += 1
            if mid and end:
                ours_part = result[start + 1 : mid]
                theirs_part = result[mid + 1 : end]
                blocks.append((ours_part, theirs_part))
            i = j + 1
        else:
            i += 1
    return blocks


class TestMyersDiff(unittest.TestCase):
    def test_identical_files(self):
        a = lines("a", "b", "c")
        ops = myers_diff(a, a)
        self.assertEqual(len(ops), 1)
        self.assertEqual(ops[0].op, OpType.EQUAL)
        self.assertEqual(ops[0].a_end - ops[0].a_start, 3)

    def test_all_insert(self):
        a = []
        b = lines("x", "y")
        ops = myers_diff(a, b)
        self.assertEqual(len(ops), 1)
        self.assertEqual(ops[0].op, OpType.INSERT)
        self.assertEqual(ops[0].b_end - ops[0].b_start, 2)

    def test_all_delete(self):
        a = lines("x", "y")
        b = []
        ops = myers_diff(a, b)
        self.assertEqual(len(ops), 1)
        self.assertEqual(ops[0].op, OpType.DELETE)
        self.assertEqual(ops[0].a_end - ops[0].a_start, 2)

    def test_modify_single_line(self):
        a = lines("a", "b", "c")
        b = lines("a", "B", "c")
        ops = myers_diff(a, b)
        types = [op.op for op in ops]
        self.assertIn(OpType.DELETE, types)
        self.assertIn(OpType.INSERT, types)

    def test_insert_in_middle(self):
        a = lines("a", "c")
        b = lines("a", "b", "c")
        ops = myers_diff(a, b)
        insert_ops = [op for op in ops if op.op == OpType.INSERT]
        self.assertEqual(len(insert_ops), 1)
        self.assertEqual(insert_ops[0].a_start, 1)

    def test_lcs_like(self):
        a = lines("A", "B", "C", "D", "E")
        b = lines("A", "X", "C", "Y", "E")
        ops = myers_diff(a, b)
        types = [op.op for op in ops]
        self.assertEqual(types[0], OpType.EQUAL)
        self.assertIn(OpType.DELETE, types)
        self.assertIn(OpType.INSERT, types)
        self.assertEqual(types[-1], OpType.EQUAL)


class TestThreeWayMergeBasic(unittest.TestCase):
    def test_no_changes(self):
        anc = lines("line1", "line2", "line3")
        result, conflicts = three_way_merge(anc, anc[:], anc[:])
        self.assertEqual(result, anc)
        self.assertEqual(conflicts, [])

    def test_only_ours_modifies(self):
        anc = lines("a", "b", "c")
        ours = lines("a", "B", "c")
        theirs = lines("a", "b", "c")
        result, conflicts = three_way_merge(anc, ours, theirs)
        self.assertEqual(result, ours)
        self.assertEqual(conflicts, [])

    def test_only_theirs_modifies(self):
        anc = lines("a", "b", "c")
        ours = lines("a", "b", "c")
        theirs = lines("a", "B", "c")
        result, conflicts = three_way_merge(anc, ours, theirs)
        self.assertEqual(result, theirs)
        self.assertEqual(conflicts, [])

    def test_only_ours_inserts(self):
        anc = lines("a", "c")
        ours = lines("a", "b1", "b2", "c")
        theirs = lines("a", "c")
        result, conflicts = three_way_merge(anc, ours, theirs)
        self.assertEqual(result, ours)
        self.assertEqual(conflicts, [])

    def test_only_theirs_deletes(self):
        anc = lines("a", "b", "c", "d")
        ours = lines("a", "b", "c", "d")
        theirs = lines("a", "d")
        result, conflicts = three_way_merge(anc, ours, theirs)
        self.assertEqual(result, theirs)
        self.assertEqual(conflicts, [])


class TestThreeWayMergeAutoMerge(unittest.TestCase):
    def test_non_overlapping_modifications_different_areas(self):
        anc = lines("a", "b", "c", "d", "e")
        ours = lines("A", "b", "c", "d", "e")
        theirs = lines("a", "b", "c", "D", "e")
        expected = lines("A", "b", "c", "D", "e")
        result, conflicts = three_way_merge(anc, ours, theirs)
        self.assertEqual(conflicts, [])
        self.assertEqual(result, expected)

    def test_ours_beginning_theirs_end(self):
        anc = lines("1", "2", "3", "4", "5")
        ours = lines("X", "2", "3", "4", "5")
        theirs = lines("1", "2", "3", "4", "Y")
        expected = lines("X", "2", "3", "4", "Y")
        result, conflicts = three_way_merge(anc, ours, theirs)
        self.assertEqual(conflicts, [])
        self.assertEqual(result, expected)

    def test_non_overlapping_inserts(self):
        anc = lines("begin", "end")
        ours = lines("begin", "insert_ours", "end")
        theirs = lines("begin", "end", "insert_theirs")
        expected = lines("begin", "insert_ours", "end", "insert_theirs")
        result, conflicts = three_way_merge(anc, ours, theirs)
        self.assertEqual(conflicts, [])
        self.assertEqual(result, expected)

    def test_mixed_insert_and_modify_non_overlapping(self):
        anc = lines("a", "b", "c", "d", "e")
        ours = lines("a", "b", "ours_new", "c", "d", "e")
        theirs = lines("a", "b", "c", "d", "E")
        expected = lines("a", "b", "ours_new", "c", "d", "E")
        result, conflicts = three_way_merge(anc, ours, theirs)
        self.assertEqual(conflicts, [])
        self.assertEqual(result, expected)

    def test_both_delete_same_section(self):
        anc = lines("keep1", "del1", "del2", "del3", "keep2")
        ours = lines("keep1", "keep2")
        theirs = lines("keep1", "keep2")
        result, conflicts = three_way_merge(anc, ours, theirs)
        expected = lines("keep1", "keep2")
        self.assertEqual(conflicts, [])
        self.assertEqual(result, expected)

    def test_identical_modification_equivalent(self):
        anc = lines("a", "old", "c")
        ours = lines("a", "NEW", "c")
        theirs = lines("a", "NEW", "c")
        result, conflicts = three_way_merge(anc, ours, theirs)
        expected = lines("a", "NEW", "c")
        self.assertEqual(conflicts, [])
        self.assertEqual(result, expected)


class TestThreeWayMergeConflicts(unittest.TestCase):
    def test_same_line_modified_differently(self):
        anc = lines("a", "b", "c")
        ours = lines("a", "OURS", "c")
        theirs = lines("a", "THEIRS", "c")
        result, conflicts = three_way_merge(anc, ours, theirs)
        self.assertEqual(len(conflicts), 1)
        blocks = find_conflict_blocks(result)
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0][0], ["OURS"])
        self.assertEqual(blocks[0][1], ["THEIRS"])

    def test_same_line_adjacent_conflict_included(self):
        anc = lines("a", "b", "c", "d")
        ours = lines("a", "B", "C", "d")
        theirs = lines("a", "b", "X", "d")
        result, conflicts = three_way_merge(anc, ours, theirs)
        self.assertGreaterEqual(len(conflicts), 1)

    def test_both_insert_at_same_position_different(self):
        anc = lines("top", "bottom")
        ours = lines("top", "OURS_INSERT", "bottom")
        theirs = lines("top", "THEIRS_INSERT", "bottom")
        result, conflicts = three_way_merge(anc, ours, theirs)
        self.assertGreaterEqual(len(conflicts), 1)
        blocks = find_conflict_blocks(result)
        self.assertGreaterEqual(len(blocks), 1)
        found_ours = any("OURS_INSERT" in b[0] for b in blocks)
        found_theirs = any("THEIRS_INSERT" in b[1] for b in blocks)
        self.assertTrue(found_ours, f"Ours insert not found in blocks: {blocks}")
        self.assertTrue(found_theirs, f"Theirs insert not found in blocks: {blocks}")

    def test_overlapping_multi_line_conflict(self):
        anc = lines("a", "1", "2", "3", "b")
        ours = lines("a", "one", "two", "three", "b")
        theirs = lines("a", "ONE", "TWO", "THREE", "b")
        result, conflicts = three_way_merge(anc, ours, theirs)
        self.assertGreaterEqual(len(conflicts), 1)
        blocks = find_conflict_blocks(result)
        self.assertGreaterEqual(len(blocks), 1)

    def test_conflict_preserves_surrounding_context(self):
        anc = lines("ctx1", "ctx2", "x", "ctx3", "ctx4")
        ours = lines("ctx1", "ctx2", "OUR_X", "ctx3", "ctx4")
        theirs = lines("ctx1", "ctx2", "THEIR_X", "ctx3", "ctx4")
        result, conflicts = three_way_merge(anc, ours, theirs)
        self.assertIn("ctx1", result)
        self.assertIn("ctx2", result)
        self.assertIn("ctx3", result)
        self.assertIn("ctx4", result)


class TestThreeWayMergeDeleteModify(unittest.TestCase):
    def test_ours_delete_theirs_modify_same(self):
        anc = lines("keep", "del_or_mod", "keep2")
        ours = lines("keep", "keep2")
        theirs = lines("keep", "MODIFIED", "keep2")
        result, conflicts = three_way_merge(anc, ours, theirs)
        self.assertGreaterEqual(len(conflicts), 1)
        blocks = find_conflict_blocks(result)
        self.assertGreaterEqual(len(blocks), 1)
        their_side_has_mod = any("MODIFIED" in b[1] for b in blocks)
        self.assertTrue(their_side_has_mod)

    def test_theirs_delete_ours_modify_same(self):
        anc = lines("keep", "del_or_mod", "keep2")
        ours = lines("keep", "MODIFIED", "keep2")
        theirs = lines("keep", "keep2")
        result, conflicts = three_way_merge(anc, ours, theirs)
        self.assertGreaterEqual(len(conflicts), 1)
        blocks = find_conflict_blocks(result)
        self.assertGreaterEqual(len(blocks), 1)
        our_side_has_mod = any("MODIFIED" in b[0] for b in blocks)
        self.assertTrue(our_side_has_mod)

    def test_ours_delete_many_theirs_modify_partial(self):
        anc = lines("k", "a", "b", "c", "d", "k2")
        ours = lines("k", "k2")
        theirs = lines("k", "a", "B", "c", "d", "k2")
        result, conflicts = three_way_merge(anc, ours, theirs)
        self.assertGreaterEqual(len(conflicts), 1)

    def test_non_overlapping_delete_and_modify(self):
        anc = lines("A", "B", "C", "D", "E")
        ours = lines("A", "C", "D", "E")
        theirs = lines("A", "B", "C", "D", "EEE")
        result, conflicts = three_way_merge(anc, ours, theirs)
        expected = lines("A", "C", "D", "EEE")
        self.assertEqual(conflicts, [])
        self.assertEqual(result, expected)


class TestThreeWayMergeMinimizeConflict(unittest.TestCase):
    def test_partial_match_within_large_overlap(self):
        anc = lines(
            "ctx",
            "line_a",
            "line_b",
            "line_c",
            "line_d",
            "end",
        )
        ours = lines(
            "ctx",
            "LINE_A_OURS",
            "line_b",
            "line_c",
            "LINE_D_OURS",
            "end",
        )
        theirs = lines(
            "ctx",
            "LINE_A_THEIRS",
            "line_b",
            "line_c",
            "LINE_D_THEIRS",
            "end",
        )
        result, conflicts = three_way_merge(anc, ours, theirs)
        self.assertIn("ctx", result)
        self.assertIn("line_b", result)
        self.assertIn("line_c", result)
        self.assertIn("end", result)
        blocks = find_conflict_blocks(result)
        self.assertGreaterEqual(len(blocks), 1)

    def test_some_lines_same_some_different_minimize(self):
        anc = lines("a", "b", "c", "d")
        ours = lines("A", "b", "c", "D")
        theirs = lines("a", "b", "C", "d")
        result, conflicts = three_way_merge(anc, ours, theirs)
        self.assertIn("b", result)
        blocks = find_conflict_blocks(result)
        for ours_b, theirs_b in blocks:
            self.assertNotIn("b", ours_b)
            self.assertNotIn("b", theirs_b)


class TestThreeWayMergeEdgeCases(unittest.TestCase):
    def test_empty_all(self):
        result, conflicts = three_way_merge([], [], [])
        self.assertEqual(result, [])
        self.assertEqual(conflicts, [])

    def test_ancestor_empty_ours_new_file(self):
        result, conflicts = three_way_merge([], lines("a", "b"), [])
        self.assertEqual(result, lines("a", "b"))
        self.assertEqual(conflicts, [])

    def test_ancestor_empty_theirs_new_file(self):
        result, conflicts = three_way_merge([], [], lines("a", "b"))
        self.assertEqual(result, lines("a", "b"))
        self.assertEqual(conflicts, [])

    def test_ancestor_empty_both_different_new_files(self):
        result, conflicts = three_way_merge(
            [], lines("ours1", "ours2"), lines("theirs1", "theirs2")
        )
        self.assertGreaterEqual(len(conflicts), 1)

    def test_ancestor_empty_both_same_new_files(self):
        content = lines("a", "b", "c")
        result, conflicts = three_way_merge([], content[:], content[:])
        self.assertEqual(result, content)
        self.assertEqual(conflicts, [])

    def test_modify_first_line_only(self):
        anc = lines("first", "mid", "last")
        ours = lines("FIRST_OURS", "mid", "last")
        theirs = lines("first", "mid", "LAST_THEIRS")
        result, conflicts = three_way_merge(anc, ours, theirs)
        self.assertEqual(conflicts, [])
        self.assertEqual(result[0], "FIRST_OURS")
        self.assertEqual(result[-1], "LAST_THEIRS")

    def test_modify_last_line_only(self):
        anc = lines("a", "b", "c")
        ours = lines("A", "b", "c")
        theirs = lines("a", "b", "C")
        result, conflicts = three_way_merge(anc, ours, theirs)
        self.assertEqual(conflicts, [])
        self.assertEqual(result[0], "A")
        self.assertEqual(result[-1], "C")


class TestThreeWayMergeComplex(unittest.TestCase):
    def test_multiple_non_overlapping_changes(self):
        anc = lines(
            "h1", "h2",
            "sec1_a", "sec1_b",
            "m1", "m2",
            "sec2_a", "sec2_b",
            "t1", "t2",
        )
        ours = lines(
            "H1_OURS", "h2",
            "SEC1_OURS", "sec1_b",
            "m1", "m2",
            "sec2_a", "sec2_b",
            "t1", "t2",
        )
        theirs = lines(
            "h1", "h2",
            "sec1_a", "sec1_b",
            "m1", "m2",
            "sec2_a", "SEC2_THEIRS",
            "t1", "T2_THEIRS",
        )
        result, conflicts = three_way_merge(anc, ours, theirs)
        self.assertEqual(conflicts, [])
        self.assertEqual(result[0], "H1_OURS")
        self.assertIn("SEC1_OURS", result)
        self.assertIn("SEC2_THEIRS", result)
        self.assertIn("T2_THEIRS", result)

    def test_mixed_conflict_and_automerge(self):
        anc = lines(
            "safe_top",
            "conflict_here",
            "safe_mid",
            "also_conflict",
            "safe_bot",
        )
        ours = lines(
            "safe_top",
            "CONFLICT_OURS_1",
            "safe_mid",
            "CONFLICT_OURS_2",
            "safe_bot",
        )
        theirs = lines(
            "safe_top",
            "CONFLICT_THEIRS_1",
            "safe_mid",
            "CONFLICT_THEIRS_2",
            "safe_bot",
        )
        result, conflicts = three_way_merge(anc, ours, theirs)
        self.assertIn("safe_top", result)
        self.assertIn("safe_mid", result)
        self.assertIn("safe_bot", result)
        blocks = find_conflict_blocks(result)
        self.assertGreaterEqual(len(blocks), 1)
        all_ours_conflict_lines = []
        all_theirs_conflict_lines = []
        for o, t in blocks:
            all_ours_conflict_lines.extend(o)
            all_theirs_conflict_lines.extend(t)
        self.assertIn("CONFLICT_OURS_1", all_ours_conflict_lines)
        self.assertIn("CONFLICT_OURS_2", all_ours_conflict_lines)
        self.assertIn("CONFLICT_THEIRS_1", all_theirs_conflict_lines)
        self.assertIn("CONFLICT_THEIRS_2", all_theirs_conflict_lines)

    def test_realistic_code_merge(self):
        anc = lines(
            "def foo():",
            "    a = 1",
            "    b = 2",
            "    c = 3",
            "    return a + b + c",
        )
        ours = lines(
            "def foo():",
            "    a = 100",
            "    b = 2",
            "    c = 3",
            "    return a + b + c",
        )
        theirs = lines(
            "def foo():",
            "    a = 1",
            "    b = 2",
            "    c = 300",
            "    return a + b + c",
        )
        result, conflicts = three_way_merge(anc, ours, theirs)
        self.assertEqual(conflicts, [])
        expected = lines(
            "def foo():",
            "    a = 100",
            "    b = 2",
            "    c = 300",
            "    return a + b + c",
        )
        self.assertEqual(result, expected)

    def test_realistic_code_conflict(self):
        anc = lines(
            "x = 0",
            "y = 0",
            "z = x + y",
        )
        ours = lines(
            "x = 1",
            "y = 0",
            "z = x * y",
        )
        theirs = lines(
            "x = 2",
            "y = 3",
            "z = x + y",
        )
        result, conflicts = three_way_merge(anc, ours, theirs)
        self.assertGreaterEqual(len(conflicts), 1)


def run_tests():
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    suite.addTests(loader.loadTestsFromTestCase(TestMyersDiff))
    suite.addTests(loader.loadTestsFromTestCase(TestThreeWayMergeBasic))
    suite.addTests(loader.loadTestsFromTestCase(TestThreeWayMergeAutoMerge))
    suite.addTests(loader.loadTestsFromTestCase(TestThreeWayMergeConflicts))
    suite.addTests(loader.loadTestsFromTestCase(TestThreeWayMergeDeleteModify))
    suite.addTests(loader.loadTestsFromTestCase(TestThreeWayMergeMinimizeConflict))
    suite.addTests(loader.loadTestsFromTestCase(TestThreeWayMergeEdgeCases))
    suite.addTests(loader.loadTestsFromTestCase(TestThreeWayMergeComplex))

    runner = unittest.TextTestRunner(verbosity=2)
    return runner.run(suite)


if __name__ == "__main__":
    print("=" * 70)
    print("三方合并引擎测试套件")
    print("=" * 70)
    result = run_tests()
    print()
    print("=" * 70)
    if result.wasSuccessful():
        print("全部测试通过!")
    else:
        print(f"失败: {len(result.failures)} 个失败, {len(result.errors)} 个错误")
    print("=" * 70)
