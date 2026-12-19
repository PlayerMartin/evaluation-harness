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


def imported(line: str, test_file: str, new_file: str) -> bool:
    """Whether the gate counts `line`, added to `test_file`, as importing the new file `new_file`."""
    gold = diff(new_file, added=("export {};",), new=True)
    return flags(gold, diff(test_file, added=(line,))) == [f"Hidden interface (ACC-10): {new_file}"]


def test_hidden_file_imports() -> None:
    """ACC-10: a test importing the file the gold patch creates, however the import is written, flags the file."""
    cases = [
        ("import { a } from './a';", "src/a.test.ts", "src/a.ts"),  # same folder
        ("import { a } from '../src/a';", "test/a.test.ts", "src/a.ts"),  # parent folder
        ('import { a } from "../src/a.js";', "test/a.test.ts", "src/a.ts"),  # TypeScript ESM names it `.js`
        ("const a = require('../lib/a.js');", "test/a.test.js", "lib/a.js"),  # CommonJS
        ("var a = require( './../lib/a.js' );", "test/a.test.js", "lib/a.js"),  # stdlib's spacing
        ("import r from '../src/range';", "test/a.test.ts", "src/range/index.ts"),  # a folder's index
        ("const { a } = await import('../src/a.js');", "test/a.test.ts", "src/a.ts"),  # dynamic
        ("import '../src/setup';", "test/a.test.ts", "src/setup.ts"),  # side effect only
        ("export * from '../src/a';", "test/helpers.ts", "src/a.ts"),  # a re-export
        ("import { a } from '~/utils/a';", "test/a.test.ts", "src/utils/a.ts"),  # `~` alias
        ("import { a } from '@/utils/a';", "test/a.test.ts", "src/utils/a.ts"),  # `@` alias
        ("import { a } from '#utils/a';", "test/a.test.ts", "src/utils/a.ts"),  # subpath import
        ("import { a } from '@org/pkg/utils/a';", "test/a.test.ts", "packages/pkg/src/utils/a.ts"),  # scoped package
        ("import { a } from 'pkg/utils/a';", "test/a.test.ts", "packages/pkg/src/utils/a.ts"),  # package
        ("import s from '@org/sorter';", "test/a.test.ts", "packages/sorter/src/sorter.ts"),  # a package's root
    ]
    for line, test_file, new_file in cases:
        assert imported(line, test_file, new_file), line


def test_hidden_file_import_edge_cases() -> None:
    """Gate edge cases (ACC-10): an import flags the new file only when it can load it. A file of the same name
    elsewhere, a longer or shorter name, or a folder boundary inside a name don't; every spelling Node and bundlers
    accept for the file does."""
    loads = [
        ("import a from './';", "src/index.test.ts", "src/index.ts"),  # the folder the test is in
        ("import a from '../errors';", "src/a.test.ts", "errors.ts"),  # a folder import may load `errors.ts`
        ("import a from './a.mjs';", "src/a.test.mts", "src/a.mts"),  # `.mjs` names `.mts`
        ("import a from './a.cjs';", "src/a.test.ts", "src/a.cts"),  # `.cjs` names `.cts`
        ("import a from './data.json';", "src/a.test.ts", "src/data.json"),
        ("import s from './styles.css';", "src/a.test.ts", "src/styles.css"),  # a non-JS file by its full name
        ("import W from './worker?worker';", "src/a.test.ts", "src/worker.ts"),  # Vite query
        ("import a from '~/lazy/errors';", "test/a.test.ts", "src/schema/lazy/errors.ts"),
        ("import a from '~/range';", "test/a.test.ts", "src/range/index.ts"),  # an alias to a folder's index
        ("import lodash from 'lodash';", "test/a.test.ts", "src/lodash.ts"),  # a root by name: flagged, may be wrong
        ("// import a from './a';", "src/a.test.ts", "src/a.ts"),  # a commented-out import: flagged, erring safe
    ]
    for line, test_file, new_file in loads:
        assert imported(line, test_file, new_file), line
    misses = [
        ('import { A } from "../../mod.ts";', "command/test/command/a_test.ts", "command/config/mod.ts"),  # cliffy
        ("import { E } from '~/errors/index.js';", "test/a.test.ts", "src/schema/lazy/errors.ts"),  # dynamodb
        ("var M = require( './../lib' ).Module;", "pkg/test/test.module.js", "pkg/examples/module.js"),  # stdlib
        ("import a from './a';", "src/a.test.ts", "test/a.ts"),  # the same name in another folder
        ("import a from '../../../a';", "src/a.test.ts", "a.ts"),  # above the repo root
        ("import a from '~/err';", "test/a.test.ts", "src/errors.ts"),  # a shorter name
        ("import a from '~/errors';", "test/a.test.ts", "src/errors-old.ts"),  # a longer name
        ("import a from '~/lazy/errors';", "test/a.test.ts", "src/xlazy/errors.ts"),  # a folder ending in the name
        ("import s from './styles.css';", "src/a.test.ts", "src/styles.ts"),  # another extension
        ("import s from '@org/sorter';", "test/a.test.ts", "packages/sorter/src/other.ts"),  # a root, another name
        ("import a from './range/index';", "src/a.test.ts", "src/range.ts"),  # an explicit index
    ]
    for line, test_file, new_file in misses:
        assert not imported(line, test_file, new_file), line
