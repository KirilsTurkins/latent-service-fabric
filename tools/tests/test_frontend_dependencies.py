"""Check nested project dependencies before Go, Java and TypeScript compiler work."""
import json
import unittest
from unittest.mock import patch

from tools import go_capsule_build, go_capsule_project, java_capsule_build, java_capsule_project
from tools.typescript_guest import build as typescript_build, project as typescript_project
from tools.tests.frontend_dependency_fixture import FrontendFixture


class FrontendDependencies(unittest.TestCase):
    def frontends(self):
        for language, build, project, inputs in (
            ('java', java_capsule_build, java_capsule_project, {}),
            ('go', go_capsule_build, go_capsule_project, {
                'go-resolved.lock.json': b'{"fixture":"stops-before-module-compiler"}'}),
            ('typescript', typescript_build, typescript_project, {
                'package.json': b'{"name":"boundary-only","version":"1.0.0","dependencies":{}}',
                'package-lock.json': b'{"name":"boundary-only","version":"1.0.0","lockfileVersion":3,"packages":{}}',
                'npm-resolved.lock.json': b'{"fixture":"stops-before-npm-bundler"}'}),
        ):
            yield language, build, project.create, inputs

    def invoke(self, build, value):
        args = (value.app, value.output, value.tool, None, 'https://example.invalid/reviewed-source')
        if value.language == 'go':
            build.build(*args, offline_cache=value.tools)
        elif value.language == 'java':
            build.build(*args, value.tools, offline_cache=value.tools)
        else:
            build.build(*args, tools=value.tools)

    def test_outer_reviewed_capture_materializes_before_compiler_without_original_source(self):
        for language, build, create, inputs in self.frontends():
            with self.subTest(language=language):
                value = FrontendFixture(self, language, create, native_inputs=inputs)
                called = []
                with (
                    patch.object(build, 'prepare', side_effect=value.prepare_boundary(self, called)),
                    patch.object(build, 'Compiler', side_effect=AssertionError('compiler must not run')) as compiler,
                    self.assertRaisesRegex(ValueError, 'intentional-before-language-compiler-boundary'),
                ):
                    self.invoke(build, value)
                self.assertEqual(called, [value.owner])
                compiler.assert_not_called()
                value.assert_observed(self)
                failure = json.loads((value.output / 'BUILD-FAILED.json').read_bytes())
                self.assertEqual(failure['stage'], 'application-dependencies')

    def test_approval_and_integrity_checked_before_language_compiler(self):
        for language, build, create, inputs in self.frontends():
            for mutate, error in ((FrontendFixture.shadow, 'ambiguous-application-lock'),
                                  (FrontendFixture.tamper, 'artifact-integrity')):
                with self.subTest(language=language, error=error):
                    value = FrontendFixture(self, language, create, native_inputs=inputs)
                    mutate(value)
                    with patch.object(build, 'Compiler') as compiler, self.assertRaisesRegex(ValueError, error):
                        self.invoke(build, value)
                    compiler.assert_not_called()
                    self.assertFalse((value.output / 'BUILD-COMPLETE.json').exists())
