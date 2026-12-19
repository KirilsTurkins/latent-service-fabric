"""Independent browser observer. These tools never enter the application's search path."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess

from tools.dev_workflow.common import require


def prepare(support: Path):
    """Use the same locked driver and real page assertions as the maintained API example."""
    directory = support / 'browser'
    node, npm = shutil.which('node.exe'), shutil.which('npm.cmd')
    require(node and npm and os.name == 'nt', 'Windows browser observation tools unavailable')
    locations = [Path(os.environ[name]) for name in ('ProgramFiles(x86)', 'ProgramFiles') if os.environ.get(name)]
    browsers = (root / exe for exe in ('Microsoft/Edge/Application/msedge.exe', 'Google/Chrome/Application/chrome.exe')
                for root in locations)
    executable = next((p for p in browsers if p.is_file()), None)
    require(executable, 'browser observation requires a separate Chromium installation')
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        'SYSTEMROOT', 'WINDIR', 'USERPROFILE', 'LOCALAPPDATA', 'APPDATA', 'PROGRAMDATA', 'TEMP', 'TMP',
        'PATHEXT', 'COMSPEC', 'SYSTEMDRIVE', 'HOMEDRIVE', 'HOMEPATH', 'PATH', 'USERNAME', 'PROGRAMFILES',
        'PROGRAMFILES(X86)', 'PROGRAMW6432', 'PROCESSOR_ARCHITECTURE', 'NUMBER_OF_PROCESSORS'}}
    result = subprocess.run([npm, 'ci', '--ignore-scripts', '--no-fund', '--no-audit'], env=env, cwd=directory,
                            stdin=subprocess.DEVNULL, capture_output=True, timeout=180)
    require(not result.returncode, 'browser observer installation failed')

    def observe(ingress):
        require(re.fullmatch(r'http://127\.0\.0\.1:[1-9][0-9]{3,4}/', ingress), 'use the approved local site')
        result = subprocess.run([node, directory / 'browser.mjs', directory, executable, ingress[:-1]],
                                cwd=directory, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=75)
        require(not result.returncode and len(result.stdout) < 2048, 'installed browser interaction failed')
        outcome = json.loads(result.stdout)
        require(outcome['passed'] and outcome['actualButtonAndCapsule'] and outcome['apiFallbackExcluded']
                and outcome['pageErrors'] == 0, 'browser did not call the local API')
        return outcome
    return observe
