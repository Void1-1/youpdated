"""add watched sources from common dependency files"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping, Sequence
from urllib.parse import parse_qs, urlsplit
from urllib.request import url2pathname
from xml.etree import ElementTree as ET

from .config import ConfigError
from .edit import RULE_KEYS, claims, entry_text
from .registry import all_sources
from .sources.base import ConfigEntryError, Source, url_parts

# package.json sections that list packages
NPM_SECTIONS = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")
# composer.json sections that list packages
COMPOSER_SECTIONS = ("require", "require-dev")
# npm package names, old ones with capitals included
_NPM_NAME_RE = re.compile(
    r"^(?:@[a-z0-9~-][a-z0-9._~-]*/)?[a-z0-9~-][a-z0-9._~-]*$", re.IGNORECASE
)
# Composer platform packages (PHP/runtime/extension), not on Packagist
_COMPOSER_PLATFORM_RE = re.compile(
    r"^(?:php(?:-64bit|-ipv6|-zts|-debug)?|hhvm|(?:ext|lib)-[a-z0-9](?:(?:[_.-][a-z0-9]+)*[a-z0-9]*)|composer(?:-(?:plugin|runtime)-api)?)$",
    re.IGNORECASE,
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
# Cargo.toml dependency table keys; target tables may repeat them (including pre-2024 underscore aliases)
_CARGO_DEP_KEYS = (
    "dependencies",
    "dev-dependencies",
    "dev_dependencies",
    "build-dependencies",
    "build_dependencies",
)
# `gem "rails", "~> 7"`, `gem("pg")`, and `source "https://rubygems.org" do`
_GEMFILE_GEM_RE = re.compile(r"""^gem\s*\(?\s*(["'])(.+?)\1(.*)$""")
_GEMFILE_SOURCE_RE = re.compile(r"""^source\s*\(?\s*(["'])(.+?)\1(.*)$""")
# `git "..." do`, `path "..." do`, `github "..." do`, `gist`, `bitbucket`, or custom `git_source`
_GEMFILE_BLOCK_RE = re.compile(r"""^(\w+)\s*\(?\s*(["'])(.+?)\2""")
_GEMFILE_BLOCK_PREFIXES = {
    "git": "",
    "path": "",
    "github": "https://github.com/",
    "gist": "https://gist.github.com/",
    "bitbucket": "https://bitbucket.org/",
}
# `git: "..."` and the older `:git => "..."`
_GEMFILE_OPTION_RE = re.compile(r"""(?:(\w+):|:(\w+)\s*=>)\s*(["'])(.*?)\3""")
# a `gemspec` line pulls its dependencies from a .gemspec file, which is not read
_GEMFILE_GEMSPEC_RE = re.compile(r"^gemspec\b")
# `eval_gemfile "..."` pulls in another Gemfile, which is not read
_GEMFILE_EVAL_RE = re.compile(r"^eval_gemfile\b")
# `git_source(:gitlab) { |repo| ... }` registers a custom git shorthand option/block
_GEMFILE_GIT_SOURCE_RE = re.compile(r"""^git_source\s*\(?\s*(?::(\w+)|(["'])(\w+)\2)""")
# block arguments after `do` or `{`, such as `do |p|`
_GEMFILE_BLOCK_ARGS_RE = re.compile(r"^\|[^|]*\|\s*")
# blocks that open without `do` or `{`, such as `if RUBY_VERSION >= "3.0"`
_GEMFILE_OPENER_RE = re.compile(r"^(?:if|unless|case|begin|while|until|for|def|class|module)\b")
# words that end a statement or open/close a block outside a string
_GEMFILE_KEYWORDS = {"do", "then", "else", "elsif", "end"}
# A channel's or playlist's feed, which the `youtube` source reads with fallbacks for its outages
_YOUTUBE_HOSTS = ("youtube.com", "www.youtube.com", "m.youtube.com")
# A GitHub repo's feeds: `/o/r/releases.atom`, `/o/r/tags.atom`, `/o/r/commits.atom`, `/o/r/commits/main.atom`
_GITHUB_FEED_RE = re.compile(
    r"^/(?P<repo>[\w.-]+/[\w.-]+)/(?:(?P<kind>releases|tags)|(?P<commits>commits)(?:/(?P<branch>[^?#]+?))?)\.atom$"
)
# sources whose claim on a feed's address is only a guess from its ending
_NOT_FEEDS = ("feed", "json")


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
    if name == "go.mod":
        return "go.mod"
    if name == "composer.json":
        return "composer.json"
    if name in ("brewfile", ".brewfile") or name.endswith(".brewfile"):
        return "Brewfile"
    if name in ("gemfile", "gems.rb"):
        return "Gemfile"
    # requirements.txt, requirements-dev.txt, requirements.in, requirements/base.txt
    if path.suffix.lower() in (".txt", ".in") and (
        "requirements" in name or path.parent.name.lower() == "requirements"
    ):
        return "requirements.txt"
    if name == "pyproject.toml":
        return "pyproject.toml"
    if name == "cargo.toml":
        return "Cargo.toml"
    if path.suffix.lower() == ".opml":
        return "OPML"
    if fallback is not None:
        return fallback
    if _looks_like_winget_export(path):
        return "winget"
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


# composer.json

def read_composer_json(path: Path, found: Found) -> None:
    try:
        doc = json.loads(_read(path))
    except json.JSONDecodeError as exc:
        raise ConfigError(f"{path} is not valid JSON: {exc}") from exc
    if not isinstance(doc, dict):
        raise ConfigError(f"{path} is not a composer.json: its top level is not an object")

    packagist_on, other_repos = _composer_repositories(doc.get("repositories"))
    for repo in other_repos:
        found.warn(
            f"{path} also installs from {repo}; a package from there is watched on Packagist, "
            "which may not be the same package"
        )

    for section in COMPOSER_SECTIONS:
        listed = doc.get(section)
        if not isinstance(listed, dict):
            continue
        for name in listed:
            if _COMPOSER_PLATFORM_RE.match(name):
                found.skip(name, "provided by PHP or Composer, not a Packagist package")
            elif not packagist_on:
                found.skip(name, "packagist.org is disabled in composer.json")
            else:
                found.add("packagist", name)


def _composer_repositories(value: object) -> tuple[bool, list[str]]:
    """(packagist enabled, non-Packagist repository sources)"""
    packagist_on = True
    other: list[str] = []
    if isinstance(value, list):
        for repo in value:
            if not isinstance(repo, dict):
                continue
            packagist = False
            for key, entry in repo.items():
                if not _is_packagist_key(key):
                    continue
                packagist = True
                if entry is False or (isinstance(entry, dict) and entry.get("disable") is True):
                    packagist_on = False
                elif isinstance(entry, dict) and isinstance(entry.get("url"), str) and not _is_packagist_repo(entry.get("url")):
                    other.append(entry["url"])
            if packagist:
                continue
            kind = str(repo.get("type", "")).lower()
            if kind == "composer" and _is_packagist_repo(repo.get("url")):
                continue
            if kind == "package" and isinstance(repo.get("package"), dict):
                other.append(f"inline package repository ({repo['package'].get('name', 'package')})")
            elif kind:
                where = repo.get("url")
                other.append(f"{kind} repository {where}" if isinstance(where, str) else f"{kind} repository")
    elif isinstance(value, dict):
        for key, repo in value.items():
            if _is_packagist_key(key):
                if repo is False or (isinstance(repo, dict) and repo.get("disable") is True):
                    packagist_on = False
                elif isinstance(repo, dict) and isinstance(repo.get("url"), str) and not _is_packagist_repo(repo.get("url")):
                    other.append(repo["url"])
                continue
            if repo is False:
                continue
            if isinstance(repo, dict):
                kind = str(repo.get("type", key)).lower()
                where = repo.get("url")
                if kind == "composer" and _is_packagist_repo(where):
                    continue
                other.append(f"{kind} repository {where}" if isinstance(where, str) else f"{kind} repository {key}")
            else:
                other.append(str(key))
    return packagist_on, other


def _is_packagist_key(key: object) -> bool:
    """whether a ``repositories`` key names Packagist itself"""
    if not isinstance(key, str):
        return False
    if key.lower() == "packagist":
        return True
    try:
        host = urlsplit(f"//{key}").hostname
    except ValueError:
        return False
    return host in ("packagist.org", "repo.packagist.org")


def _is_packagist_repo(url: object) -> bool:
    if not isinstance(url, str):
        return False
    parts = url_parts(url)
    return bool(parts) and parts[0].lower() in ("packagist.org", "repo.packagist.org")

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

# Cargo.toml

def read_cargo_toml(path: Path, found: Found) -> None:
    """crate dependencies from a Cargo.toml, under crates"""
    import tomllib

    try:
        doc = tomllib.loads(_read(path))
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path} is not valid TOML: {exc}") from exc
    workspace = _table(_table(doc, "workspace"), "dependencies")
    # `[patch.crates-io]` replaces a crates.io crate's source outright,
    # so a crate patched to a path, git repo, or other registry is
    # installed from there, not from crates.io
    patches = _table(_table(doc, "patch"), "crates-io")
    for name, spec in _cargo_deps(doc):
        if isinstance(spec, dict) and spec.get("workspace") is True:
            inherited = workspace.get(name)
            # no workspace table here: watch the name, as before
            spec = inherited if isinstance(inherited, (dict, str)) else name
        if isinstance(spec, dict):
            crate = spec["package"] if isinstance(spec.get("package"), str) else name
            why = _cargo_not_crates_io(spec)
        elif isinstance(spec, str):
            crate, why = name, None
        else:
            found.skip(name, "a dependency that isn't a name or table")
            continue
        if why is None and isinstance(patches.get(crate), dict):
            why = _cargo_not_crates_io(patches[crate])
        if why is not None:
            found.skip(crate, why)
            continue
        found.add("crates", crate)


def _cargo_not_crates_io(spec: dict) -> str | None:
    """why a Cargo dependency or patch spec isn't installed from crates.io"""
    if "path" in spec:
        return f"installed from `{spec['path']}`, not crates.io"
    if "git" in spec:
        return f"installed from `{spec['git']}`, not crates.io"
    registry = spec.get("registry")
    if registry is not None and registry != "crates-io":
        return f"installed from registry `{registry}`, not crates.io"
    return None


def _cargo_deps(doc: dict) -> Iterator[tuple[str, object]]:
    """each crate a Cargo.toml lists, from the root and the target tables"""
    for key in _CARGO_DEP_KEYS:
        for name, spec in _table(doc, key).items():
            yield name, spec
    for target in _table(doc, "target").values():
        if not isinstance(target, dict):
            continue
        for key in _CARGO_DEP_KEYS:
            for name, spec in _table(target, key).items():
                yield name, spec
    for name, spec in _table(_table(doc, "workspace"), "dependencies").items():
        yield name, spec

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
    # ``None`` is a block that keeps the surrounding source; ``""`` is a rubygems.org block
    blocks: list[str | None] = []
    git_sources: list[str] = []
    hashes = 0
    after_opener = False

    def block_source() -> str | None:
        for reason in reversed(blocks):
            if reason is not None:
                return reason or None
        return default

    def code_of(text: str) -> str:
        nonlocal after_opener
        code = text.strip()
        if after_opener:
            code = _GEMFILE_BLOCK_ARGS_RE.sub("", code, count=1)
            after_opener = False
        return code

    def source_reason(url: str) -> str:
        return f"installed from {url}, not rubygems.org"

    def record_git_source(code: str) -> bool:
        match = _GEMFILE_GIT_SOURCE_RE.match(code)
        if match is None:
            return False
        name = match.group(1) or match.group(3)
        if name and name not in git_sources:
            git_sources.append(name)
        return True

    def statement(text: str) -> None:
        nonlocal default
        code = code_of(text)
        if not code:
            return
        if _GEMFILE_GEMSPEC_RE.match(code):
            found.warn(f"{path} uses a `gemspec`, whose dependencies are not read")
            return
        if _GEMFILE_EVAL_RE.match(code):
            found.warn(f"{path} uses `eval_gemfile`, whose dependencies are not read")
            return
        if record_git_source(code):
            return
        match = _GEMFILE_SOURCE_RE.match(code)
        if match is not None:
            url = match.group(2).strip()
            default = None if _is_rubygems(url) else source_reason(url)
            return
        match = _GEMFILE_GEM_RE.match(code)
        if match is not None:
            name, options = match.group(2).strip(), match.group(3)
            why = _gemfile_elsewhere(options, block_source(), git_sources)
            if why is None:
                found.add("rubygems", name)
            else:
                found.skip(name, why)
            return
        if _GEMFILE_OPENER_RE.match(code):
            # `if`, `group`-like openers, and other blocks keep the gems inside them
            blocks.append(None)

    def opener(text: str) -> None:
        nonlocal after_opener
        code = code_of(text)
        match = _GEMFILE_SOURCE_RE.match(code)
        if match is not None:
            url = match.group(2).strip()
            blocks.append("" if _is_rubygems(url) else source_reason(url))
        elif record_git_source(code):
            blocks.append(None)
        elif _GEMFILE_GEMSPEC_RE.match(code) or _GEMFILE_EVAL_RE.match(code) or _GEMFILE_GEM_RE.match(code):
            statement(code)
            blocks.append(None)
        else:
            # `git`, `path`, `github`, `gist`, `bitbucket`, and custom git_source blocks
            blocks.append(_gemfile_block(code, git_sources))
        after_opener = True

    for code in _gemfile_lines(_read(path)):
        pending = ""
        for token in _ruby_tokens(code):
            if token == "{":
                head = pending.rstrip()
                if hashes or not head or head[-1] in ",=:([":
                    # a hash literal, part of the statement being read
                    hashes += 1
                    pending += "{"
                else:
                    opener(pending)
                    pending = ""
            elif token == "do":
                opener(pending)
                pending = ""
            elif token == "}":
                if hashes:
                    hashes -= 1
                    pending += "}"
                else:
                    statement(pending)
                    pending = ""
                    after_opener = False
                    if blocks:
                        blocks.pop()
            elif token == "end":
                statement(pending)
                pending = ""
                if blocks:
                    blocks.pop()
            elif token in (";", "then", "else", "elsif"):
                statement(pending)
                pending = ""
            else:
                pending += token
        statement(pending)
        hashes = 0


def _gemfile_lines(text: str) -> list[str]:
    """Code lines with comments stripped and trailing-comma continuations joined."""
    joined: list[str] = []
    current = ""
    for line in text.splitlines():
        code = _ruby_code(line).strip()
        if not code:
            continue
        current = f"{current} {code}" if current else code
        if not current.endswith(","):
            joined.append(current)
            current = ""
    if current:
        joined.append(current)
    return joined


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


def _ruby_tokens(code: str) -> list[str]:
    """``code`` split at ``;``, braces, and block keywords outside a string"""
    tokens: list[str] = []
    text: list[str] = []
    index = 0
    while index < len(code):
        char = code[index]
        if char in "\"'":
            end = index + 1
            while end < len(code):
                if code[end] == "\\":
                    end += 2
                elif code[end] == char:
                    end += 1
                    break
                else:
                    end += 1
            text.append(code[index:end])
            index = end
        elif char in ";{}":
            if text:
                tokens.append("".join(text))
                text = []
            tokens.append(char)
            index += 1
        elif char.isalpha() or char == "_":
            end = index + 1
            while end < len(code) and (code[end].isalnum() or code[end] == "_"):
                end += 1
            word = code[index:end]
            before = code[index - 1] if index else ""
            after = code[end] if end < len(code) else ""
            if (
                word in _GEMFILE_KEYWORDS
                and not (before.isalnum() or before in (".", "_", ":"))
                and after not in (":", "?", "!", "=")
            ):
                if text:
                    tokens.append("".join(text))
                    text = []
                tokens.append(word)
            else:
                text.append(word)
            index = end
        else:
            text.append(char)
            index += 1
    if text:
        tokens.append("".join(text))
    return tokens


def _gemfile_options(text: str) -> dict[str, str]:
    """``git: "..."`` and ``:git => "..."`` as ``{git: ...}``"""
    return {
        match.group(1) or match.group(2): match.group(4)
        for match in _GEMFILE_OPTION_RE.finditer(text)
    }


def _gemfile_block(code: str, git_sources: Sequence[str] = ()) -> str | None:
    """reason gems in this git/path/github/gist/bitbucket/git_source block aren't from rubygems.org, or None"""
    match = _GEMFILE_BLOCK_RE.match(code)
    if match is None:
        return None
    kind = match.group(1)
    target = match.group(3).strip()
    if kind in _GEMFILE_BLOCK_PREFIXES:
        return f"installed from {_GEMFILE_BLOCK_PREFIXES[kind]}{target}, not rubygems.org"
    if kind in git_sources:
        return f"installed from git source `{kind}` (`{target}`), not rubygems.org"
    return None


def _gemfile_elsewhere(options: str, source: str | None, git_sources: Sequence[str] = ()) -> str | None:
    """why a gem isn't from rubygems.org"""
    given = _gemfile_options(options)
    if "git" in given:
        return f"installed from {given['git']}, not rubygems.org"
    if "github" in given:
        return f"installed from https://github.com/{given['github']}, not rubygems.org"
    if "gist" in given:
        return f"installed from https://gist.github.com/{given['gist']}, not rubygems.org"
    if "bitbucket" in given:
        return f"installed from https://bitbucket.org/{given['bitbucket']}, not rubygems.org"
    if "path" in given:
        return f"installed from {given['path']}, not rubygems.org"
    for name in git_sources:
        if name in given:
            return f"installed from git source `{name}` (`{given[name]}`), not rubygems.org"
    url = given.get("source")
    if url:
        return None if _is_rubygems(url) else f"installed from {url}, not rubygems.org"
    return source


def _is_rubygems(url: str) -> bool:
    parts = url_parts(url)
    return bool(parts) and parts[0] in _RUBYGEMS_HOSTS


# go.mod

_GO_TOKEN_RE = re.compile(r'"(?:\\.|[^"\\])*"|`[^`]*`|[()]|[^\s()]+')


def read_go_mod(path: Path, found: Found) -> None:
    """required modules, skipping ones replaced by a local path"""
    directives = _go_directives(_read(path))
    local: set[str] = set()
    replaced: dict[str, str] = {}
    for kind, fields in directives:
        if kind != "replace":
            continue
        module, target = _go_replace(fields)
        if not module or not target:
            continue
        if _go_local_path(target):
            local.add(module)
        elif target != module:
            replaced[module] = target

    indirect = 0
    for kind, fields in directives:
        if kind != "require":
            continue
        required = _go_require(fields)
        if required is None:
            continue
        module, is_indirect = required
        if module in local:
            found.skip(module, f"replaced by a local path in {path.name}")
            continue
        if is_indirect:
            indirect += 1
            continue
        found.add("go", module)
        if module in replaced and module in found.entries.get("go", []):
            found.warn(
                f"{path} replaces {module} with {replaced[module]}; "
                f"{module} is watched, not {replaced[module]}"
            )
    if indirect:
        found.warn(
            f"{path} leaves out {indirect} indirect Go module requirement"
            f"{'' if indirect == 1 else 's'}"
        )


def _go_directives(text: str) -> list[tuple[str, list[str]]]:
    """(directive, fields) for single lines and block contents"""
    directives: list[tuple[str, list[str]]] = []
    block: str | None = None
    for raw in text.splitlines():
        code, _, comment = raw.partition("//")
        line = code.strip()
        if not line:
            continue
        fields = _go_fields(line)
        comment_fields = comment.split()
        if comment_fields == ["indirect"] or (
            len(comment_fields) >= 2 and comment_fields[0] == "indirect;"
        ):
            fields.append("// indirect")
        if block is not None:
            if line == ")":
                block = None
                continue
            if fields:
                directives.append((block, fields))
            continue
        if line == ")":
            continue
        if not fields:
            continue
        kind = fields[0]
        if len(fields) > 1 and fields[1] == "(":
            block = kind
            continue
        directives.append((kind, fields[1:]))
    return directives


def _go_fields(line: str) -> list[str]:
    fields: list[str] = []
    for token in _GO_TOKEN_RE.findall(line):
        if token[0] in ('"', "`"):
            fields.append(token[1:-1])
        else:
            fields.append(token)
    return fields


def _go_require(fields: list[str]) -> tuple[str, bool] | None:
    # module version [// indirect]
    if len(fields) >= 2:
        return fields[0], "// indirect" in fields
    return None


def _go_replace(fields: list[str]) -> tuple[str | None, str | None]:
    # old [v] => new [v]
    if "=>" not in fields:
        return None, None
    arrow = fields.index("=>")
    left = fields[:arrow]
    right = fields[arrow + 1 :]
    if not left or not right:
        return None, None
    module = left[0]
    target = right[0]
    return module, target


def _go_local_path(value: str) -> bool:
    """Match Go's modfile.IsDirectoryPath across Unix and Windows path forms."""
    if value in (".", "..") or value.startswith(("./", "../", "/", ".\\", "..\\", "\\")):
        return True
    # Windows drive letter followed by `:`
    return len(value) >= 2 and value[0].isalpha() and value[1] == ":"


# OPML

def read_opml(path: Path, found: Found) -> None:
    """the feeds a feed reader exports, in any folder: each ``<outline>`` with an ``xmlUrl``"""
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise ConfigError(f"cannot read {path}: {exc.strerror or exc}") from exc
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise ConfigError(f"cannot read {path}: it is not OPML ({exc})") from exc
    if root.tag != "opml":
        raise ConfigError(f"cannot read {path}: expected an <opml> document, found <{root.tag}>")
    repos: dict[str, tuple[list[str], str | None]] = {}
    for outline in root.iter("outline"):
        url = next((v.strip() for k, v in outline.attrib.items() if k.lower() == "xmlurl"), "")
        github = _github_feed(url) if url else None
        if github is not None:
            repo, kind, branch = github
            kinds, had = repos.setdefault(repo, ([], None))
            if kind not in kinds:
                kinds.append(kind)
            repos[repo] = (kinds, branch or had)
        elif url:
            _add_feed(url, found)
    for repo, (kinds, branch) in repos.items():
        if kinds == ["releases"]:
            found.add("git", repo)
        else:
            found.add("git", {"repo": repo, "watch": kinds, **({"branch": branch} if branch else {})})


def _add_feed(url: str, found: Found) -> None:
    """under the source made for its site, else `feed`"""
    youtube = _youtube_entry(url)
    if youtube is not None:
        found.add("youtube", youtube)
        return
    parts = urlsplit(url)
    if (parts.hostname or "").endswith(".itch.io") and parts.path.endswith("/devlog.rss") and not parts.query:
        found.add("itch", url.removesuffix("/devlog.rss"))
        return
    try:
        claimed = claims(url)
    except ConfigError:
        claimed = {}
    sources = all_sources()
    specific = {
        name: entry for name, entry in claimed.items()
        if name not in _NOT_FEEDS and not getattr(sources.get(name), "fallback", False)
    }
    if len(specific) == 1:
        [(source, entry)] = specific.items()
        found.add(source, entry)
    else:
        found.add("feed", url)


def _github_feed(url: str) -> tuple[str, str, str | None] | None:
    """``(owner/repo, kind, branch)`` of a GitHub repo's releases, tags, or commits feed, which `git` reads"""
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in ("github.com", "www.github.com") or parts.query:
        return None
    match = _GITHUB_FEED_RE.match(parts.path)
    if match is None:
        return None
    return match.group("repo"), match.group("kind") or "commits", match.group("branch")


def _youtube_entry(url: str) -> str | None:
    """the channel id or playlist URL of a YouTube feed, which the `youtube` source watches"""
    parts = urlsplit(url)
    if parts.hostname not in _YOUTUBE_HOSTS or parts.path.rstrip("/") != "/feeds/videos.xml":
        return None
    query = parse_qs(parts.query)
    if query.get("channel_id"):
        return query["channel_id"][0]
    if query.get("playlist_id"):
        return f"https://www.youtube.com/playlist?list={query['playlist_id'][0]}"
    return None

# winget export

_WINGET_EXPORT_SCHEMA = "https://aka.ms/winget-packages.schema.2.0.json"


def _looks_like_winget_export(path: Path) -> bool:
    """True when a file is a winget export (by $schema)."""
    try:
        doc = json.loads(_read(path))
    except (ConfigError, json.JSONDecodeError):
        return False
    return isinstance(doc, dict) and doc.get("$schema") == _WINGET_EXPORT_SCHEMA


def read_winget_export(path: Path, found: Found) -> None:
    """packages from a `winget export` JSON file"""
    try:
        doc = json.loads(_read(path))
    except json.JSONDecodeError as exc:
        raise ConfigError(f"{path} is not valid JSON: {exc}") from exc
    if not isinstance(doc, dict):
        raise ConfigError(f"{path} is not a winget export: its top level is not an object")
    sources = doc.get("Sources")
    if not isinstance(sources, list):
        raise ConfigError(f"{path} is not a winget export: expected a Sources list")
    for source in sources:
        if not isinstance(source, dict):
            found.warn(f"{path} has a source entry that is not an object")
            continue
        details = source.get("SourceDetails")
        name = details.get("Name") if isinstance(details, dict) else None
        source_name = name.strip() if isinstance(name, str) else ""
        packages = source.get("Packages")
        if not isinstance(packages, list):
            found.warn(f"{path} has a source without a Packages list")
            continue
        if source_name != "winget":
            why = (
                f"from winget source `{source_name}`, not winget"
                if source_name
                else "from a source other than winget"
            )
            for pkg in packages:
                if not isinstance(pkg, dict):
                    continue
                ident = pkg.get("PackageIdentifier")
                if isinstance(ident, str) and ident.strip():
                    found.skip(ident.strip(), why)
            continue
        for pkg in packages:
            if not isinstance(pkg, dict):
                continue
            ident = pkg.get("PackageIdentifier")
            if isinstance(ident, str) and ident.strip():
                found.add("winget", ident.strip())


READERS: dict[str, Callable[[Path, Found], None]] = {
    "package.json": read_package_json,
    "composer.json": read_composer_json,
    "requirements.txt": read_requirements,
    "pyproject.toml": read_pyproject,
    "go.mod": read_go_mod,
    "Cargo.toml": read_cargo_toml,
    "Brewfile": read_brewfile,
    "Gemfile": read_gemfile,
    "OPML": read_opml,
    "winget": read_winget_export,
}
