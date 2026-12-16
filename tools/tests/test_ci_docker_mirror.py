"""Exercise the hosted Docker setup without access to any daemon."""
import json
import os
import unittest
from unittest.mock import patch

from tools import ci_docker_mirror as mirror


HOSTED = {"GITHUB_ACTIONS": "true", "RUNNER_ENVIRONMENT": "github-hosted", "RUNNER_OS": "Linux"}
LOCAL = b"unix:///var/run/docker.sock\n"


class DockerMirrorTests(unittest.TestCase):
    def test_preserves_settings_and_mirror_order(self):
        original = {"features": {"containerd-snapshotter": True}, "registry-mirrors": ["https://first.example"]}
        data = mirror.with_cache(json.dumps(original).encode())
        self.assertEqual(json.loads(data), {**original, "registry-mirrors": ["https://first.example", mirror.CACHE]})
        self.assertIsNone(mirror.with_cache(data))
        self.assertIsNone(mirror.with_cache(b'{"registry-mirrors":["https://mirror.gcr.io/"]}'))
        for malformed in (b"[]", b"broken", b'{"registry-mirrors":null}', b'{"registry-mirrors":[1]}'):
            with self.assertRaises(ValueError):
                mirror.with_cache(malformed)

    @patch.object(mirror, "command")
    def test_no_local_self_hosted_or_remote_setup(self, run):
        for env in ({}, {**HOSTED, "RUNNER_ENVIRONMENT": "self-hosted"}, {**HOSTED, "RUNNER_OS": "Windows"},
                    {**HOSTED, "DOCKER_HOST": "tcp://example.invalid"}, {**HOSTED, "DOCKER_CONTEXT": "other"}):
            with patch.dict(os.environ, env, clear=True), self.assertRaises(RuntimeError):
                mirror.configure()
        run.assert_not_called()

    @patch.dict(os.environ, HOSTED, clear=True)
    @patch.object(mirror, "command")
    def test_refuses_remote_context_and_running_containers_before_sudo(self, run):
        for outputs in ([b"tcp://example.invalid"], [LOCAL, b"active\n"]):
            run.side_effect = outputs
            with self.assertRaisesRegex(RuntimeError, "idle local"):
                mirror.configure()
        self.assertTrue(all(call.args[0] == "docker" for call in run.call_args_list))

    @patch.dict(os.environ, HOSTED, clear=True)
    @patch.object(mirror.Path, "is_symlink", return_value=False)
    @patch.object(mirror.Path, "exists", return_value=True)
    @patch.object(mirror, "command")
    def test_verifies_effective_daemon_configuration(self, run, _exists, _link):
        run.side_effect = [LOCAL, b"", b'{"debug":false}', b"", b"", b'["https://mirror.gcr.io/"]']
        mirror.configure()
        write, restart = run.call_args_list[3:5]
        self.assertEqual(write.args, (*mirror.SUDO, "/usr/bin/tee", mirror.CONFIG))
        self.assertEqual(json.loads(write.kwargs["data"]), {"debug": False, "registry-mirrors": [mirror.CACHE]})
        self.assertEqual(restart.args, (*mirror.SUDO, "/usr/bin/systemctl", "restart", "docker"))
        run.side_effect = [LOCAL, b"", b'{"registry-mirrors":["https://mirror.gcr.io/"]}', b"[]"]
        with self.assertRaisesRegex(RuntimeError, "did not take effect"):
            mirror.configure()
