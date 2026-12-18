"""Materialize reviewed Go sources for offline native library comparisons."""
from pathlib import Path

from tools.application_dependencies import prepare
from tools.application_dependency_store import directory_files
from tools.build_observation import build_environment
from tools.go_application_dependencies import configure
from tools.phase2_operator_process import require


def native_environment(observed, work: Path, root: Path):
    """Materialize the reviewed modules and Linux Go environment for a stock library build."""
    for name, data in observed.files.items():
        path = work / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    closure = prepare(observed.dependency_root, work, root, 'go')
    require(closure is not None, 'go-http-native-reference-captured-closure-required')
    selected = configure(closure, work)
    for name, data in directory_files(Path(selected['downloadCache'])).items():
        path = root / 'modules/cache/download' / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    environment = build_environment(root)
    environment.update(GOTOOLCHAIN='local', GOWORK='off', GOENV='off', CGO_ENABLED='0',
        GOOS='linux', GOARCH='amd64', GOCACHE=str(root/'cache'), GOMODCACHE=str(root/'modules'),
        GOPROXY='off', GOSUMDB='off', GONOPROXY='none', GONOSUMDB='none', GOPRIVATE='', GOFLAGS='-mod=readonly')
    return closure, selected, environment
