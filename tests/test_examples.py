from __future__ import annotations

import ast
from pathlib import Path


def test_all_examples_parse_and_keep_static_required_metadata() -> None:
    root = Path(__file__).parents[1] / "examples"
    examples = sorted(root.glob("*.py"))

    assert examples
    for example in examples:
        source = example.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(example))
        values: dict[str, object] = {}
        for node in tree.body:
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    if (
                        isinstance(target, ast.Name)
                        and target.id in {"__id__", "__name__"}
                        and node.value is not None
                    ):
                        values[target.id] = ast.literal_eval(node.value)
        assert isinstance(values.get("__id__"), str), example
        assert isinstance(values.get("__name__"), str), example
