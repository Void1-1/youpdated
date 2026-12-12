"""add watched sources from common dependency files"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping
from urllib.parse import urlsplit
from urllib.request import url2pathname

from .config import ConfigError
from .edit import RULE_KEYS, entry_text
from .registry import all_sources
from .sources.base import ConfigEntryError, Source, url_parts

# package.json sections that list packages
NPM_SECTIONS = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")
# npm package names, old ones with capitals included
_NPM_NAME_RE = re.compile(
    r"^(?:@[a-z0-9~-][a-z0-9._~-]*/)?[a-z0-9~-][a-z0-9._~-]*$", re.IGNORECASE
)
# node-semver's range grammar, for yarn's `npm:^4`
_XR = r"(?:[xX*]|\d+)"
_PARTIAL = rf"v?{_XR}(?:\.{_XR}(?:\.{_XR}(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?)?)?"
_SIMPLE = rf"(?:(?:[<>]=?|=|~|\^)\s*)?{_PARTIAL}"
_RANGE = rf"(?:{_PARTIAL}\s+-\s+{_PARTIAL}|{_SIMPLE}(?:\s+{_SIMPLE})*)?"
_SEMVER_RANGE_RE = re.compile(rf"^\s*{_RANGE}(?:\s*\|\|\s*{_RANGE})*\s*$")
# what npm and pip install from a file instead of a registry
_NPM_ARCHIVES = (".tgz", ".tar", ".tar.gz")
_ARCHIVES = (".whl", ".zip", ".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tar.xz")
_PYPI_HOSTS = ("pypi.org", "pypi.python.org")
_RUBYGEMS_HOSTS = ("rubygems.org",)
_COMMENT_RE = re.compile(r"(^|\s+)#.*$")
# `user:token@` in a URL
_CREDENTIALS_RE = re.compile(r"(?<=://)[^/\s@]+@")
# `brew "wget"`, `cask 'firefox', args: {...}`, `mas("Xcode", id: 497799835)`
_BREWFILE_RE = re.compile(r"""^\s*([a-z_]+)\s*\(?\s*(["'])(.+?)\2""")
# other `brew bundle` entries, which no source watches
_BUNDLE_KINDS = ("mas", "vscode", "go", "cargo", "uv", "flatpak", "whalebrew")
# `gem "rails", "~> 7"`, `gem("pg")`, and `source "https://rubygems.org" do`
_GEMFILE_GEM_RE = re.compile(r"""^gem\s*\(?\s*(["'])(.+?)\1(.*)$""")
_GEMFILE_SOURCE_RE = re.compile(r"""^source\s*\(?\s*(["'])(.+?)\1(.*)$""")
_GEMFILE_GIT_BLOCK_RE = re.compile(r"""^git\s*\(?\s*(["'])(.+?)\1""")
_GEMFILE_PATH_BLOCK_RE = re.compile(r"""^path\s*\(?\s*(["'])(.+?)\1""")
_GEMFILE_GITHUB_BLOCK_RE = re.compile(r"""^github\s*\(?\s*(["'])(.+?)\1""")
# `git: "..."` and the older `:git => "..."`
_GEMFILE_OPTION_RE = re.compile(r"""(?:(\w+):|:(\w+)\s*=>)\s*(["'])(.*?)\3""")
# a line opening a block, such as `group :test do` or `platforms :ruby do |p|`
_GEMFILE_BLOCK_RE = re.compile(r"\bdo\s*(?:\|[^|]*\|)?$")
# blocks that open without `do`, such as `if RUBY_VERSION >= "3.0"`
_GEMFILE_OPENER_RE = re.compile(r"^(?:if|unless|case|begin|while|until|for|def|class|module)\b")
_GEMFILE_END_RE = re.compile(r"^end\b")


@dataclass
class Found:
    """entries read for sources"""

    # a string, or a mapping with the source's fields: `{browser: chrome, channel: beta}`
    entries: dict[str, list[str | dict[str, Any]]] = field(default_factory=dict)
    skipped: list[tuple[str, str]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    _seen: set[tuple[str, str]] = field(default_factory=set, init=False, repr=False)
    _sources: dict[str, Source] = field(default_factory=all_sources, init=False, repr=False)

    def add(self, source: str, entry: str | Mapping[str, Any]) -> None:
        """``entry`` under ``source`` if the source reads it"""
        if isinstance(entry, Mapping):
            entry = dict(entry)
            # The version you have goes in the scanner's `Installed.version`
            rules = sorted(entry.keys() & set(RULE_KEYS))
            if rules:
                self.skip(entry_text(entry), f"a found entry can't set {', '.join(rules)}")
                return
        try:
            targets = self._sources[source].targets([entry])
        except ConfigEntryError as exc:
            self.skip(entry_text(entry), str(exc).removeprefix(f"sources.{source}: "))
            return
        keys = {(source, t.key) for t in targets}
        if keys <= self._seen:
            return
        self._seen |= keys
        self.entries.setdefault(source, []).append(entry)

    def skip(self, what: str, why: str) -> None:
        """once each, without credentials"""
        skipped = (_redact(what), _redact(why))
        if skipped not in self.skipped:
            self.skipped.append(skipped)

    def warn(self, warning: str) -> None:
        warning = _redact(warning)
        if warning not in self.warnings:
            self.warnings.append(warning)


def read_file(path: Path, found: Found, fallback: str | None = None) -> None:
    """entries from ``path``, read as named or as ``fallback``"""
    # not is_file(): a pipe is fine, `<(pip freeze)`
    if not path.exists():
        raise ConfigError(f"no file at {path}")
    READERS[file_kind(path, fallback)](path, found)


def file_kind(path: Path, fallback: str | None = None) -> str:
    name = path.name.lower()
    if name == "package.json":
        return "package.json"
    if name in ("brewfile", ".brewfile") or name.endswith(".brewfile"):
        return "Brewfile"
    if name == "gemfile":
        return "Gemfile"
    # requirements.txt, requirements-dev.txt, requirements.in, requirements/base.txt
    if path.suffix.lower() in (".txt", ".in") and (
        "requirements" in name or path.parent.name.lower() == "requirements"
    ):
        return "requirements.txt"
    if name == "pyproject.toml":
        return "pyproject.toml"
    if fallback is not None:
        return fallback
    raise ConfigError(
        f"can't tell what kind of file {path} is; name with --format "
        f"({' | '.join(READERS)})"
    )


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise ConfigError(f"cannot read {path}: {exc.strerror or exc}") from exc
    except UnicodeDecodeError as exc:
        raise ConfigError(f"cannot read {path}: it is not UTF-8 text") from exc


def _redact(text: str) -> str:
    return _CREDENTIALS_RE.sub("", text)

# package.json

def read_package_json(path: Path, found: Found) -> None:
    try:
        doc = json.loads(_read(path))
    except json.JSONDecodeError as exc:
        raise ConfigError(f"{path} is not valid JSON: {exc}") from exc
    if not isinstance(doc, dict):
        raise ConfigError(f"{path} is not a package.json: its top level is not an object")
    for section in NPM_SECTIONS:
        listed = doc.get(section)
        if not isinstance(listed, dict):
            continue
        for name, spec in listed.items():
            spec = spec.strip() if isinstance(spec, str) else ""
            package = _npm_package(name, spec)
            if package is None:
                found.skip(name, f"installed from `{spec}`, not npm registry")
            elif not _NPM_NAME_RE.match(package):
                found.skip(name, f"`{package}` is not an npm package name")
            else:
                found.add("npm", package)


def _npm_package(name: str, spec: str) -> str | None:
    """registry package a dependency installs, or None"""
    protocol, colon, rest = spec.partition(":")
    if colon and protocol == "npm":
        # `npm:real@^1`, `npm:@scope/real`, or yarn's `npm:^1` for this name
        if _SEMVER_RANGE_RE.match(rest):
            return name
        at = rest.find("@", 1)
        return rest[:at] if at > 0 else rest
    if colon and protocol == "catalog":
        # pnpm and bun keep the range in the workspace; still the registry
        return name
    # other protocols, paths, tarballs, and `owner/repo`
    if colon or "/" in spec or "\\" in spec or spec.startswith("."):
        return None
    if spec.lower().endswith(_NPM_ARCHIVES):
        return None
    return name

# requirements.txt

@dataclass
class _Pip:
    """what one `pip install -r` is told, includes and all"""

    names: list[str] = field(default_factory=list)
    index: str | None = None
    extra: list[str] = field(default_factory=list)
    no_index: bool = False
    read: set[Path] = field(default_factory=set)


def read_requirements(path: Path, found: Found) -> None:
    """requirements pip would install from PyPI, following ``-r``"""
    pip = _Pip()
    _read_pip(path, found, pip)
    # index options cover every requirement, wherever they are written
    if pip.no_index:
        elsewhere = "pip is told not to use an index"
    elif pip.index:
        elsewhere = f"installed from {pip.index}, not PyPI"
    else:
        elsewhere = None
    for name in pip.names:
        if elsewhere:
            found.skip(name, elsewhere)
        else:
            found.add("pypi", name)
    for url in pip.extra:
        found.warn(
            f"{path} also installs from {url}; a package from there is watched on PyPI, "
            "which may not be the same package"
        )


def _read_pip(path: Path, found: Found, pip: _Pip) -> None:
    resolved = path.resolve()
    if resolved in pip.read:
        return
    pip.read.add(resolved)

    for line in _logical_lines(_read(path)):
        if line.startswith("-"):
            flag, value = _option(line)
            if flag in ("-r", "--requirement"):
                include = _included(value, path)
                if include is None:
                    found.skip(value, "a requirements file at a URL is not fetched")
                else:
                    _read_pip(include, found, pip)
            elif flag in ("-e", "--editable"):
                found.skip(value, "an editable install, not from PyPI")
            elif flag in ("-i", "--index-url"):
                pip.index = None if _is_pypi(value) else value
            elif flag == "--extra-index-url":
                pip.extra.append(value)
            elif flag == "--no-index":
                pip.no_index = True
            continue

        words = []
        for word in line.split():
            if word.startswith("-"):
                break
            words.append(word)
        name = _pypi_name(" ".join(words), found)
        if name is not None:
            pip.names.append(name)


def _pypi_name(text: str, found: Found) -> str | None:
    """project a PEP 508 requirement installs from an index, or None after skipping it"""
    from packaging.requirements import InvalidRequirement, Requirement

    try:
        requirement = Requirement(text)
    except InvalidRequirement:
        found.skip(text, "not a PyPI requirement")
        return None
    if requirement.url:
        found.skip(requirement.name, f"installed from {requirement.url}, not PyPI")
        return None
    if requirement.name.lower().endswith(_ARCHIVES):
        found.skip(text, "a local file, not PyPI")
        return None
    return requirement.name


def _included(value: str, path: Path) -> Path | None:
    """file ``-r value`` in ``path`` names, or None for a URL"""
    parts = urlsplit(value)
    if parts.scheme == "file":
        return Path(url2pathname(parts.path))
    if "://" in value:
        return None
    return path.parent / Path(value).expanduser()


def _logical_lines(text: str) -> list[str]:
    """lines joined at trailing ``\\``, without comments or blanks"""
    joined: list[str] = []
    pending = ""
    for raw in text.splitlines():
        # as in pip, a comment never continues
        comment = raw.lstrip().startswith("#")
        if raw.endswith("\\") and not comment:
            pending += raw[:-1]
            continue
        joined.append(pending + (" " + raw if comment else raw))
        pending = ""
    joined.append(pending)
    lines = (_COMMENT_RE.sub("", line).strip() for line in joined)
    return [line for line in lines if line]


def _option(line: str) -> tuple[str, str]:
    """``-r file``, ``-rfile``, ``--requirement=file`` as ``(flag, value)``"""
    flag, *rest = line.split(None, 1)
    value = rest[0] if rest else ""
    if flag.startswith("--") and "=" in flag:
        flag, _, value = flag.partition("=")
    elif not flag.startswith("--") and len(flag) > 2:
        flag, value = flag[:2], flag[2:]
    return flag, value.strip()

# pyproject.toml

def read_pyproject(path: Path, found: Found) -> None:
    """PEP 621 dependencies, extras, and PEP 735 groups, with uv's sources and indexes"""
    import tomllib

    from packaging.utils import canonicalize_name

    try:
        doc = tomllib.loads(_read(path))
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path} is not valid TOML: {exc}") from exc
    project = _table(doc, "project")
    tool = _table(doc, "tool")
    uv = _table(tool, "uv")

    listed = _strings(project.get("dependencies"))
    for extra in _table(project, "optional-dependencies").values():
        listed += _strings(extra)
    for group in _table(doc, "dependency-groups").values():
        listed += _strings(group)

    dynamic = [
        key for key in ("dependencies", "optional-dependencies")
        if key in _strings(project.get("dynamic"))
    ]
    if dynamic:
        found.warn(
            f"{path} leaves its {' and '.join(dynamic)} to the build backend "
            "(`dynamic`), so they are not read"
        )
    poetry = _table(tool, "poetry")
    if "dependencies" in poetry or "group" in poetry:
        found.warn(f"{path} lists dependencies under [tool.poetry], which are not read")

    own = project.get("name")
    own = canonicalize_name(own) if isinstance(own, str) else None
    indexes = _uv_indexes(uv)
    sources = {canonicalize_name(name): spec for name, spec in _table(uv, "sources").items()}
    if uv.get("no-index") is True:
        elsewhere = "uv is told not to use an index"
    else:
        default = next(
            (url for url, default, _ in indexes.values() if default), uv.get("index-url")
        )
        elsewhere = (
            f"installed from {default}, not PyPI"
            if isinstance(default, str) and not _is_pypi(default)
            else None
        )

    for text in listed:
        name = _pypi_name(text, found)
        if name is None or canonicalize_name(name) == own:
            # `demo[test]` is not another project
            continue
        why = _uv_source(sources.get(canonicalize_name(name)), indexes) or elsewhere
        if why:
            found.skip(name, why)
        else:
            found.add("pypi", name)

    extra = [url for url, default, explicit in indexes.values() if not default and not explicit]
    extra += _strings(uv.get("extra-index-url"))
    for url in extra:
        if not _is_pypi(url):
            found.warn(
                f"{path} also installs from {url}; a package from there is watched on PyPI, "
                "which may not be the same package"
            )


def _table(doc: object, key: str) -> dict:
    value = doc.get(key) if isinstance(doc, dict) else None
    return value if isinstance(value, dict) else {}


def _strings(value: object) -> list[str]:
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def _is_pypi(url: str) -> bool:
    parts = url_parts(url)
    return bool(parts) and parts[0] in _PYPI_HOSTS


def _uv_indexes(uv: dict) -> dict[str, tuple[str, bool, bool]]:
    """``[[tool.uv.index]]`` by name, as ``(url, default, explicit)``"""
    indexes: dict[str, tuple[str, bool, bool]] = {}
    listed = uv.get("index")
    for index in listed if isinstance(listed, list) else []:
        url = index.get("url") if isinstance(index, dict) else None
        if isinstance(url, str):
            name = index.get("name")
            key = name if isinstance(name, str) else url
            indexes[key] = (url, index.get("default") is True, index.get("explicit") is True)
    return indexes


def _uv_source(spec: object, indexes: dict[str, tuple[str, bool, bool]]) -> str | None:
    """why a ``[tool.uv.sources]`` entry isn't PyPI"""
    for one in spec if isinstance(spec, list) else [spec]:
        if not isinstance(one, dict):
            continue
        if one.get("workspace") is True:
            return "a workspace member, not from PyPI"
        for key in ("git", "url", "path"):
            if isinstance(one.get(key), str):
                return f"installed from {one[key]}, not PyPI"
        index = one.get("index")
        if isinstance(index, str):
            url = indexes.get(index, (None,))[0]
            if url is None:
                return f"installed from uv index `{index}`, not PyPI"
            if not _is_pypi(url):
                return f"installed from {url}, not PyPI"
    return None

# Brewfile

def read_brewfile(path: Path, found: Found) -> None:
    """``brew`` and ``cask`` lines, like ``brew bundle dump``"""
    for line in _read(path).splitlines():
        match = _BREWFILE_RE.match(line)
        if match is None:
            continue
        kind, name = match.group(1), match.group(3).strip()
        if kind == "brew":
            found.add("homebrew", name.removeprefix("homebrew/core/"))
        elif kind == "cask":
            found.add("homebrew", f"cask:{name.removeprefix('homebrew/cask/')}")
        elif kind in _BUNDLE_KINDS:
            found.skip(f"{kind} {name}", f"no source watches `{kind}` entries")

# Gemfile

def read_gemfile(path: Path, found: Found) -> None:
    """``gem`` lines, with gems from outside rubygems.org skipped"""
    default: str | None = None
    blocks: list[str | None] = []
    for line in _read(path).splitlines():
        code = _ruby_code(line).strip()
        if not code:
            continue
        source = next((reason for reason in reversed(blocks) if reason is not None), default)
        match = _GEMFILE_SOURCE_RE.match(code)
        if match is not None:
            url = match.group(2).strip()
            reason = None if _is_rubygems(url) else f"installed from {url}, not rubygems.org"
            if _GEMFILE_BLOCK_RE.search(match.group(3)):
                blocks.append(reason)
            else:
                default = reason
            continue
        block = _gemfile_block(code)
        if block is not None:
            blocks.append(block)
            continue
        match = _GEMFILE_GEM_RE.match(code)
        if match is not None:
            name, options = match.group(2).strip(), match.group(3)
            why = _gemfile_elsewhere(options, source)
            if why is None:
                found.add("rubygems", name)
            else:
                found.skip(name, why)
        if _GEMFILE_BLOCK_RE.search(code) or _GEMFILE_OPENER_RE.match(code):
            # `group`, `platforms`, and other blocks keep the gems inside them
            blocks.append(None)
        elif _GEMFILE_END_RE.match(code) and blocks:
            blocks.pop()


def _ruby_code(line: str) -> str:
    """``line`` without its comment, keeping a `#` inside a string"""
    quote = ""
    for index, char in enumerate(line):
        if quote:
            if char == quote:
                quote = ""
        elif char in "\"'":
            quote = char
        elif char == "#":
            return line[:index]
    return line


def _gemfile_options(text: str) -> dict[str, str]:
    """``git: "..."`` and ``:git => "..."`` as ``{git: ...}``"""
    return {
        match.group(1) or match.group(2): match.group(4)
        for match in _GEMFILE_OPTION_RE.finditer(text)
    }


def _gemfile_block(code: str) -> str | None:
    """reason gems in this block aren't from rubygems.org, or None"""
    if not _GEMFILE_BLOCK_RE.search(code):
        return None
    match = _GEMFILE_GIT_BLOCK_RE.match(code)
    if match is not None:
        return f"installed from {match.group(2).strip()}, not rubygems.org"
    match = _GEMFILE_PATH_BLOCK_RE.match(code)
    if match is not None:
        return f"installed from {match.group(2).strip()}, not rubygems.org"
    match = _GEMFILE_GITHUB_BLOCK_RE.match(code)
    if match is not None:
        repo = match.group(2).strip()
        return f"installed from https://github.com/{repo}, not rubygems.org"
    return None


def _gemfile_elsewhere(options: str, source: str | None) -> str | None:
    """why a gem isn't from rubygems.org"""
    given = _gemfile_options(options)
    if "git" in given:
        return f"installed from {given['git']}, not rubygems.org"
    if "github" in given:
        return f"installed from https://github.com/{given['github']}, not rubygems.org"
    if "path" in given:
        return f"installed from {given['path']}, not rubygems.org"
    url = given.get("source")
    if url:
        return None if _is_rubygems(url) else f"installed from {url}, not rubygems.org"
    return source


def _is_rubygems(url: str) -> bool:
    parts = url_parts(url)
    return bool(parts) and parts[0] in _RUBYGEMS_HOSTS


READERS: dict[str, Callable[[Path, Found], None]] = {
    "package.json": read_package_json,
    "requirements.txt": read_requirements,
    "pyproject.toml": read_pyproject,
    "Brewfile": read_brewfile,
    "Gemfile": read_gemfile,
}
