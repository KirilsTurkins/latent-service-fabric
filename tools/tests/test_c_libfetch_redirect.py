import unittest

from tools.c_guest import standard_facilities as profiles


class LibfetchRedirectProfile(unittest.TestCase):
    def test_only_the_selected_runtime_supplies_the_redirect_feature(self):
        flag = 'LSF_C_LIBFETCH_RELATIVE_REDIRECT'
        for profile in profiles.FETCH_PROFILES:
            with self.subTest(profile=profile):
                self.assertEqual(flag + '=1' in profiles.compiler_defines(profile, ()),
                                 profile == profiles.FETCH_REDIRECT_PROFILE)
                with self.assertRaisesRegex(ValueError, 'compiler-owned'):
                    profiles.compiler_defines(profile, (flag + '=0',))
        self.assertEqual(profiles.PROFILE_IMPORTS[profiles.FETCH_REDIRECT_PROFILE],
                         profiles.PROFILE_IMPORTS[profiles.FETCH_PROFILE])

    def test_existing_source_snapshots_keep_their_declared_profile(self):
        name = profiles.SDK_SOURCE_PREFIX + 'libfetch/relative-redirect.h'
        for profile in (profiles.FETCH_PROFILE, profiles.FETCH_STANDARD_PROFILE):
            self.assertEqual(profiles.captured_sources(profile, {}), profiles.PROFILE_SOURCES[profile])
        with self.assertRaisesRegex(ValueError, 'relative-redirect-sdk-input-missing'):
            profiles.captured_sources(profiles.FETCH_REDIRECT_PROFILE, {})
        self.assertEqual(profiles.captured_sources(profiles.FETCH_REDIRECT_PROFILE, {name: b'captured'}),
                         profiles.PROFILE_SOURCES[profiles.FETCH_PROFILE])
