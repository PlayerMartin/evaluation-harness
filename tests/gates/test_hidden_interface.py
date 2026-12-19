"""Tests for the ACC-10 gate (hidden interface)."""

from gate_helpers import diff, evidence, make_task, texts

from evalharness.acceptance.gates import hidden_interface


def flags(
    gold_patch: str, test_patch: str, instruction: str = "Fix it.", f2p: tuple[str, ...] = ("a > b",)
) -> list[str]:
    task = make_task(gold_patch=gold_patch, test_patch=test_patch, instruction=instruction, f2p=f2p)
    return texts(hidden_interface.reasons(task, evidence()))


def test_hidden_interface_in_prose() -> None:
    """Hidden interface in prose (ACC-10): a name the tests use only in a comment or a test title -> not flagged; a
    new file in a new package the instruction names, which the test imports -> flagged."""
    gold = diff("src/marker.ts", added=("export class MarkerTag {}",))
    test = diff(
        "test/marker.test.ts", added=("// MarkerTag marks the item", 'it("only MarkerTag marks it", () => isMarked());')
    )
    assert flags(gold, test) == []
    package = diff("packages/group/alpha/lib/helper.js", added=("module.exports = Helper;",), new=True)
    requires = diff("packages/group/alpha/test/a.test.js", added=("var Helper = require( './../lib/helper.js' );",))
    assert flags(package, requires, instruction="Add the package `Group/Alpha`.") == [
        "Hidden interface (ACC-10): packages/group/alpha/lib/helper.js"
    ]


def test_hidden_interface_edge_cases() -> None:
    """Gate edge cases (ACC-10): a changed test body, an index file, CommonJS and TypeScript exports, a name only
    inside an instruction word; not a name the instruction gives, one the fix removed, a short one, a default."""
    range_gold = diff("src/range.ts", added=("export function parseRange(text: string) {}",))
    body = diff("test/range.test.ts", added=("  expect(parseRange('1-2')).toEqual([1, 2]);",))
    assert flags(range_gold, body, instruction="Support ranges.", f2p=("parses ranges",)) == [
        "Hidden interface (ACC-10): parseRange"
    ]
    index = diff("src/range/index.ts", added=("export default {};",), new=True)
    assert flags(index, diff("test/a.test.ts", added=("import r from '../src/range';",))) == [
        "Hidden interface (ACC-10): src/range/index.ts"
    ]
    cjs = (
        "exports.formatRange = formatRange;",
        "module.exports.parseRange = parse;",
        "module.exports = { toRange, fromRange: f };",
    )
    uses = ("formatRange(); parseRange(); toRange(); fromRange();",)
    assert flags(diff("src/r.js", added=cjs), diff("test/r.test.js", added=uses)) == [
        "Hidden interface (ACC-10): formatRange, fromRange, parseRange, toRange"
    ]
    ts = ("export declare function parseRange(text: string): number[];", "export abstract class Shape {}")
    uses = ("parseRange('1'); new Shape();",)
    assert flags(diff("src/r.ts", added=ts), diff("test/r.test.ts", added=uses)) == [
        "Hidden interface (ACC-10): Shape, parseRange"
    ]
    range_class = diff("src/range.ts", added=("export class Range {}",))
    uses_range = diff("test/a.test.ts", added=("new Range();",))
    assert flags(range_class, uses_range, instruction="Arrange the items.") == ["Hidden interface (ACC-10): Range"]
    assert flags(range_class, uses_range, instruction="Add a `range` class.") == []
    existed = diff("src/range.ts", added=("export class Range {}",), removed=("export class Range { x }",))
    assert flags(existed, uses_range) == []
    short = diff("src/zip.ts", added=("export function zip() {}",))
    assert flags(short, diff("test/a.test.ts", added=("zip();",))) == []
    default = diff("src/helper.js", added=("module.exports = Helper;",))
    assert flags(default, diff("test/a.test.js", added=("const Helper = load(); Helper();",))) == []
