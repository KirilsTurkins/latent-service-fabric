"""Read the supported author project as data. Never load an MSBuild project."""
from __future__ import annotations

import re
from xml.etree import ElementTree

from .common import DevError, require

PROJECT = 'Capsule.csproj'
MODES = {
    'enable': b'',
    'disable': b'#nullable disable\n',
    'annotations': b'#nullable disable warnings\n',
    'warnings': b'#nullable disable annotations\n',
}


def settings(raw, *, packages):
    require(isinstance(raw, bytes) and 0 < len(raw) <= 262144 and b'<!' not in re.sub(
            rb'<!--.*?-->', b'', raw, flags=re.DOTALL) and b'\0' not in raw,
            'Capsule.csproj: expected a small UTF-8 project without an external document type')
    try:
        # Decode before parsing so the XML declaration cannot select a codec.
        root = ElementTree.fromstring(raw.decode('utf-8-sig'))
    except (ElementTree.ParseError, UnicodeError, ValueError):
        raise DevError('Capsule.csproj: invalid XML') from None
    require(root.tag == 'Project' and root.attrib == {'Sdk': 'Microsoft.NET.Sdk'},
            'Capsule.csproj: use Microsoft.NET.Sdk')
    properties, seen = {}, set()
    for group in root:
        require(group.tag in ('ItemGroup', 'PropertyGroup') and not group.attrib,
                f'Capsule.csproj: unsupported group or build hook {group.tag}')
        for item in group:
            require(not list(item), 'Capsule.csproj: nested project metadata is unsupported')
            if group.tag == 'PropertyGroup':
                require(item.tag in ('TargetFramework', 'Nullable') and item.tag not in properties and not item.attrib,
                        f'Capsule.csproj: unreviewed or duplicate property {item.tag}')
                properties[item.tag] = (item.text or '').strip()
            else:
                require(item.tag == 'PackageReference' and set(item.attrib) == {'Include', 'Version'} and
                        not (item.text or '').strip(), f'Capsule.csproj: unreviewed item {item.tag}')
                name, version = item.attrib['Include'], item.attrib['Version']
                require(re.fullmatch(r'[A-Za-z0-9._-]{1,128}', name) and name.casefold() not in seen
                        and re.fullmatch(r'(?:[A-Za-z0-9.+-]+|\[[A-Za-z0-9.+-]+\])', version),
                        'Capsule.csproj: expected unconditional exact package versions')
                seen.add(name.casefold())
    require(all(not (node.tail or '').strip() and (not list(node) or not (node.text or '').strip())
                for node in root.iter()), 'Capsule.csproj: unexpected project content')
    require(properties.get('TargetFramework') == 'net10.0', 'Capsule.csproj: use net10.0')
    require(packages or not seen, 'Capsule.csproj: changed native inputs require dependency review')
    nullable = properties.get('Nullable', 'disable')
    require(nullable in MODES, 'Capsule.csproj: use enable, disable, warnings or annotations for Nullable')
    return nullable


def apply(spec, files, authored):
    nullable = settings(authored.get(PROJECT), packages=True)
    prefix = MODES[nullable]
    # The authenticated project and generated wrappers stay nullable-enabled.
    # A source directive scopes the application option to author files only.
    if prefix:
        for path in authored:
            if path.startswith(spec.source + '/') and path.endswith('.cs'):
                key = 'app/src/' + path[len(spec.source) + 1:]
                files[key] = prefix + files[key].removeprefix(b'\xef\xbb\xbf')
    return nullable
