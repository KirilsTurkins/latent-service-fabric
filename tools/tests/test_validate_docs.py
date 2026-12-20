from __future__ import annotations

import importlib.util
import hashlib
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.tests.test_validate_issue_forms import IssueFormValidationTests

SPEC = importlib.util.spec_from_file_location(
    "validate_docs", Path(__file__).resolve().parents[1] / "validate_docs.py"
)
assert SPEC is not None and SPEC.loader is not None
validator = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(validator)

SVG = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"
role="img" aria-labelledby="title description">
<title id="title">Diagram</title><desc id="description">Its description.</desc>
<rect id="shape" width="10" height="10"/>{extra}</svg>'''


class CompatibilityEvidenceTests(unittest.TestCase):
    def test_completion_ledger_preserves_the_final_import_inspector_scope(self) -> None:
        evidence = validator.ROOT / "docs/testing/evidence"
        ledger = json.loads((evidence / "sdk-compatibility-completion-2026-10-25.json").read_text(encoding="utf-8"))
        controls = ledger["requiredExtraControls"]
        self.assertNotIn("actualUnknownImportRuntime", controls)
        projected = controls["finalImportInspector"]
        self.assertEqual(projected["evidence"], "docs/testing/evidence/six-language-final-import-controls-2026-10-21.json")
        receipt = json.loads((evidence / "six-language-final-import-controls-2026-10-21.json").read_text(encoding="utf-8"))
        self.assertEqual(projected["scope"], receipt["scope"])
        self.assertEqual(projected["scope"], "final-component-inspector-only")
        for key in ("guestComponentsCompiled", "packagesSigned", "guestInvocations"):
            with self.subTest(counter=key):
                self.assertIs(type(receipt[key]), int)
                self.assertIs(type(projected[key]), int)
                self.assertEqual(projected[key], receipt[key])
                self.assertEqual(projected[key], 0)
        self.assertIs(receipt["runtimeQualification"], False)
        self.assertIs(projected["runtimeQualification"], False)
        self.assertIs(projected["freshInstanceRuntimeEvidence"], False)
        self.assertEqual(projected["unknownImport"], "rejected-by-inspector-with-link-phase-finding")
        cases = receipt["cases"]
        self.assertEqual({row["language"] for row in cases}, {"c", "rust", "go", "java", "dotnet", "typescript"})
        self.assertEqual(len(cases), 6)
        for row in cases:
            with self.subTest(language=row["language"]):
                self.assertIs(row["originalInspectionPassed"], True)
                self.assertEqual(row["runtimeOutcome"], "not-executed")
                self.assertTrue(any(finding.get("classification") == "unknown-import"
                    and finding.get("phase") == "link" and finding.get("evidence") == "final-component"
                    for finding in row["refusal"]["findings"]))


class DocumentationValidationTests(unittest.TestCase):
    def test_application_examples_follow_actual_frontend_and_language_owners(self) -> None:
        documents = {name: (validator.ROOT / name).read_text(encoding="utf-8") for name in validator.APPLICATION_GUIDES}
        report = validator.application_guide_contracts(documents)
        self.assertGreaterEqual(report["commands"], 25)
        self.assertEqual(report["errors"], [])

    def test_first_downloads_match_the_selected_kit(self):
        from tools.dev_workflow import candidate_inputs

        selection = json.loads((validator.ROOT / "packaging/dev/release-selection.json").read_bytes())
        guide = (validator.ROOT / "docs/how-to/install-lsf.md").read_text(encoding="utf-8")
        sizes = {role: sum(item["size"] for item in bundle["files"])
                 for role, bundle in selection["bundles"].items()}
        for language in candidate_inputs.LANGUAGES:
            row = [f"`{language}`"]
            for platform, host in (("linux", "linux"), ("win32", "wsl2")):
                products = candidate_inputs.selection(platform, host, language, False, profile="standard")
                total = sizes["native"] + sum(sizes[item.directory] for item in products)
                row.append(f"{total / (1024 ** 2):.0f} MiB")
            self.assertIn("| " + " | ".join(row) + " |", guide.splitlines())

    def test_public_commands_have_a_current_guide(self):
        from tools.build_lsf_commands import group, public_parser

        def commands(parser, prefix="lsf"):
            children = group(parser)
            if children:
                for name, child in children.choices.items():
                    yield from commands(child, f"{prefix} {name}")
                return
            # The editor, cache, client and server use a positional action.
            actions = next((arg.choices for arg in parser._actions
                            if arg.dest == "action" and not arg.option_strings), None)
            if actions:
                for name in actions:
                    yield f"{prefix} {name}"
            else:
                yield prefix

        examples = set()
        for name in validator.tracked_files(validator.ROOT):
            if name.startswith("docs/") and name.endswith((".md", ".mdx")):
                text = (validator.ROOT / name).read_text(encoding="utf-8")
                examples.update(re.findall(r"(?m)(?:^ *|`)(lsf [a-z0-9-]+(?: [a-z0-9-]+)*)", text))
        missing = [command for command in commands(public_parser())
                   if not any(line == command or line.startswith(command + " ") for line in examples)]
        self.assertEqual(missing, [], "Add a command example to a current guide in docs/")

    def test_installed_examples_use_only_public_options_and_current_commands(self):
        def sample(*commands):
            return "```bash\n" + "\n".join(commands) + "\n```\n"
        report = validator.launcher_examples({
            "docs/how-to/demo.md": sample("lsf new demo --lang java --plan", "lsf client new orders --lang go",
                                         "lsf library add example --paths libraries/foo", "lsf run --guess",
                                         "lsf client inspect --inputs private", "lsf new demo --lang basic"),
            "website/versioned_docs/old/doc.md": sample("lsf historical"),
            "examples/compact-ci/build.sh": 'lsf ci build --policy "$P" --out "$OUT" --offline',
        })
        self.assertEqual(report["commands"], 7)
        self.assertEqual(len(report["errors"]), 4, report)
        for option in ("--paths", "--guess", "--inputs", "basic"):
            self.assertIn(option, " ".join(report["errors"]))

    def test_application_command_drift_is_rejected_without_executing_examples(self) -> None:
        source = "docs/start/development-workspace.md"
        examples = {
            "Invoke-LsfDev missing-command": "not a frontend command",
            "Invoke-LsfDev build --workspace $Workspace --unknown-option value": "unknown option",
            "Invoke-LsfDev invoke --workspace $Workspace --service service": "lacks --contract",
            "Invoke-LsfDev test --workspace $Workspace --environment imaginary": "unsupported --environment",
            '"$Frontend" dev test --workspace "$Workspace" \\\n  --environment imaginary': "unsupported --environment",
            "Invoke-LsfDev init $Project --bundle $Bundle `\n  --template rust/greeting": "lacks --template-sha256",
        }
        for example, expected in examples.items():
            with self.subTest(example=example):
                report = validator.application_guide_contracts({source: "```powershell\n" + example + "\n```\n"})
                self.assertTrue(any(expected in error for error in report["errors"]), report)

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.tracked: set[str] = set()

    def write(self, name: str, text: str, *, tracked: bool = True) -> Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        if tracked:
            self.tracked.add(name)
        return path

    def report(self) -> dict:
        return validator.validate_docs(self.root, self.tracked, require_documents=False)

    def test_empty_markdown_is_rejected(self) -> None:
        self.write("README.md", " \n\t\n")
        self.assertIn("empty Markdown", self.report()["errors"][0])

    def test_mdx_links_and_fences_are_in_the_exact_tracked_inventory(self) -> None:
        self.write("docs/guide.mdx", "# Guide\n[missing](absent.md)\n```tsx\n<Example />\n")
        report = self.report()
        self.assertEqual(report["documents"], 1)
        self.assertTrue(any("unclosed" in error for error in report["errors"]))
        self.assertTrue(any("missing" in error for error in report["errors"]))

    def test_historical_links_defer_only_for_exact_registered_snapshot_bytes(self) -> None:
        source = "website/versioned_docs/version-0.1-alpha/guide.md"
        document = self.write(source, "# Historical guide\n[historical code](../../sdk/old.rs)\n")
        self.assertTrue(any("unregistered" in error for error in self.report()["errors"]))
        self.write("website/versions.json", json.dumps(["0.1-alpha"]))
        self.write("website/versioned_manifests/version-0.1-alpha.json", json.dumps({
            "version": "0.1-alpha", "documentationSource": "a" * 40,
            "documents": [{"source": "docs/guide.md", "sha256": hashlib.sha256(document.read_bytes()).hexdigest()}]}))
        report = self.report()
        self.assertEqual(report["errors"], [])
        self.assertEqual(report["versioned_documents"], 1)
        self.write(source, "# Altered\n")
        self.assertTrue(any("altered" in error for error in self.report()["errors"]))

    def test_repository_document_inventory_remains_required(self) -> None:
        report = validator.validate_docs(self.root, self.tracked)
        self.assertIn("required documentation missing: README.md", report["errors"])
        self.assertIn("required documentation missing: docs/development/build-foundation.md", report["errors"])

    def test_valid_local_links_encoded_names_references_and_svg_fragment(self) -> None:
        self.write("README.md", '''# Intro
[directory](docs/)
[second](docs/Usage%20Guide.md#hello-world-1)
[third](<docs/Usage Guide.md#hello-world-1-1> "title")
[Unicode](docs/Usage%20Guide.md#caf%C3%A9)
![diagram](docs/diagram.svg#shape)
[reference][guide]
[guide]: docs/Usage%20Guide.md#named-anchor "guide"
''')
        self.write("docs/Usage Guide.md", '''# Hello, world!
# Hello, world!
# Hello-world-1
Café
====
<a id="named-anchor"></a>
''')
        self.write("docs/diagram.svg", SVG.format(extra=""))
        report = self.report()
        self.assertEqual(report["errors"], [])
        self.assertEqual(report["documents"], 2)
        self.assertEqual(report["svgs"], 1)
        self.assertGreaterEqual(report["anchors"], 5)

    def test_duplicate_slug_collision_matches_github(self) -> None:
        self.write("README.md", "# Repeat\n# Repeat-1\n# Repeat\n[third](#repeat-2)\n")
        self.assertEqual(self.report()["errors"], [])
        self.write("README.md", "# Repeat\n# Repeat-1\n# Repeat\n[absent](#repeat-3)\n")
        self.assertIn("missing anchor", self.report()["errors"][0])

    def test_code_examples_are_not_links_or_headings(self) -> None:
        self.write("README.md", '''# Real
`[inline](missing-inline.md)`
````markdown
```sh
[example](missing-fenced.md)
# Fake heading
```
````
> ~~~markdown
> [quoted](missing-quote.md)
> ~~~
<!-- [comment](missing-comment.md) -->
[actual](#real)
''')
        report = self.report()
        self.assertEqual(report["errors"], [])
        self.assertEqual(report["local_links"], 1)
        self.write("other.md", "[not a heading](README.md#fake-heading)\n")
        self.assertIn("missing anchor", self.report()["errors"][0])

    def test_shorter_or_different_fence_does_not_close_block(self) -> None:
        for text in ["````md\ntext\n```\n", "~~~md\ntext\n```\n"]:
            with self.subTest(text=text):
                self.write("README.md", text)
                self.assertEqual(len(self.report()["errors"]), 1)
                self.assertIn("README.md:1: unclosed", self.report()["errors"][0])

    def test_missing_case_wrong_and_untracked_destinations_fail(self) -> None:
        self.write("docs/Present.md", "# Present\n")
        self.write("docs/untracked.md", "# Untracked\n", tracked=False)
        self.write("README.md", "[missing](docs/missing.md)\n[case](docs/present.md)\n[untracked](docs/untracked.md)\n")
        errors = self.report()["errors"]
        self.assertEqual(len(errors), 3)
        self.assertTrue(all("missing or case-wrong" in error for error in errors))

    def test_percent_encoded_parent_cannot_escape_repository(self) -> None:
        self.write("README.md", "[escape](%2e%2e/outside.md)\n[bad](bad%zz.md)\n")
        errors = self.report()["errors"]
        self.assertEqual(len(errors), 2)
        self.assertIn("missing or case-wrong", errors[0])
        self.assertIn("invalid local URL", errors[1])

    def test_link_with_balanced_parentheses_and_title(self) -> None:
        self.write("docs/plan(v1).md", "# The plan\n")
        self.write("README.md", '[plan](docs/plan(v1).md#the-plan "version one")\n')
        self.assertEqual(self.report()["errors"], [])
        self.assertEqual(self.report()["anchors"], 1)

    def test_linked_image_checks_outer_destination_and_reference_once(self) -> None:
        self.write("README.md", "[![diagram](diagram.svg)](missing.md)\n[ref][known]\n[known]: diagram.svg\n")
        self.write("diagram.svg", SVG.format(extra=""))
        report = self.report()
        self.assertEqual(report["local_links"], 3)
        self.assertEqual(len(report["errors"]), 1)
        self.assertIn("missing.md", report["errors"][0])

    def test_missing_markdown_and_svg_anchors_fail(self) -> None:
        self.write("README.md", "# Existing\n[missing](#absent)\n![missing shape](diagram.svg#absent)\n")
        self.write("diagram.svg", SVG.format(extra=""))
        errors = self.report()["errors"]
        self.assertEqual(len(errors), 2)
        self.assertIn("missing anchor", errors[0])
        self.assertIn("missing SVG anchor", errors[1])

    def test_shared_svg_rules_reject_script_and_missing_accessibility(self) -> None:
        self.write("README.md", "![diagram](diagram.svg)\n")
        self.write("diagram.svg", SVG.format(extra="<script>alert(1)</script>"))
        self.assertTrue(any("disallowed <script>" in error for error in self.report()["errors"]))
        self.write("diagram.svg", '<svg xmlns="http://www.w3.org/2000/svg"/>')
        self.assertTrue(any("aria-labelledby" in error for error in self.report()["errors"]))

    def test_only_tracked_documents_are_read_and_evidence_is_not_parsed(self) -> None:
        self.write("README.md", "[evidence](benchmarks/result.json)\n")
        self.write("benchmarks/result.json", "deliberately not JSON")
        self.write("untracked.md", "```unclosed\n", tracked=False)
        self.write("untracked.svg", "invalid XML", tracked=False)
        read_text = Path.read_text

        def guarded(path: Path, *args, **kwargs):
            self.assertNotEqual(path.suffix, ".json", "evidence contents must not be read")
            return read_text(path, *args, **kwargs)

        with patch.object(Path, "read_text", guarded):
            report = self.report()
        self.assertEqual(report["errors"], [])
        self.assertEqual((report["documents"], report["svgs"]), (1, 0))

    def test_dangling_symlink_cannot_satisfy_tracked_link(self) -> None:
        self.write("README.md", "[dangling](dangling.txt)\n")
        link = self.root / "dangling.txt"
        try:
            link.symlink_to(self.root / "missing.txt")
        except OSError:
            self.skipTest("Host does not permit creating symlinks")
        self.tracked.add("dangling.txt")
        self.assertIn("missing or case-wrong", self.report()["errors"][0])

    def test_tracked_inventory_uses_nul_records_and_disables_auto_gc(self) -> None:
        with patch.object(validator.subprocess, "check_output", return_value=b"a b.md\0docs/x.md\0") as call:
            self.assertEqual(validator.tracked_files(self.root), {"a b.md", "docs/x.md"})
        self.assertEqual(call.call_args.args[0], ["git", "-c", "gc.auto=0", "ls-files", "-z"])


    def test_empty_optional_document_set_reports_zero_documents(self):
        self.assertEqual(self.report()["documents"], 0)


if __name__ == "__main__":
    unittest.main()
