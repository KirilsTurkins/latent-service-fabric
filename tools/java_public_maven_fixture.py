"""Select the public Maven Central mirror for freshly generated qualification projects."""
from pathlib import Path

from tools.build_snapshot import canonical
from tools.java_dependency_authoring import configuration
from tools.java_dependency_resolution import CENTRAL_MIRROR, DECLARATIONS


def select_public_fixture_repository(app: Path) -> None:
    declaration = configuration(app)
    declaration['repositories'] = [{'id': 'central-mirror', 'url': CENTRAL_MIRROR}]
    with (app / DECLARATIONS).open('xb') as output:
        output.write(canonical(declaration) + b'\n')
