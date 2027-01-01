"""`import`: entries read from a package.json, composer.json, requirements.txt, pyproject.toml, Cargo.toml, Gemfile, Brewfile, OPML, or winget export"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from youpdated import crypto
from youpdated.cli import main
from youpdated.config import EXAMPLE_CONFIG, ConfigError, load_config
from youpdated.importers import Found, file_kind, read_file

PASSPHRASE = "correct horse battery staple"


def read(path, kind=None) -> Found:
    found = Found()
    read_file(path, found, kind)
    return found


def skipped(found: Found) -> list[str]:
    return [what for what, _ in found.skipped]

# package.json

def package_json(tmp_path, **sections) -> Path:
    path = tmp_path / "package.json"
    path.write_text(json.dumps({"name": "demo", **sections}), encoding="utf-8")
    return path


def test_every_dependency_section_is_read_once(tmp_path):
    path = package_json(
        tmp_path,
        dependencies={"express": "^4.19.0", "@types/node": "^20"},
        devDependencies={"typescript": "latest", "express": "4.19.2"},
        optionalDependencies={"fsevents": "*"},
        peerDependencies={"react": ">=18 <20"},
    )
    assert read(path).entries == {
        "npm": ["express", "@types/node", "typescript", "fsevents", "react"]
    }


def test_an_alias_watches_the_package_it_installs(tmp_path):
    path = package_json(
        tmp_path,
        dependencies={"lodash-es": "npm:lodash@^4", "types": "npm:@types/node@20", "bare": "npm:left-pad"},
    )
    assert read(path).entries == {"npm": ["lodash", "@types/node", "left-pad"]}


@pytest.mark.parametrize(
    "spec", ["npm:^4.17.0", "npm:1.2.3", "npm:>=1 <2", "npm:1.x || 2.x", "npm:*", "npm:"]
)
def test_an_alias_to_a_range_watches_the_package_under_its_own_name(tmp_path, spec):
    found = read(package_json(tmp_path, dependencies={"lodash": spec}))
    assert found.entries == {"npm": ["lodash"]}


def test_an_alias_to_a_name_starting_with_a_digit_is_still_a_name(tmp_path):
    found = read(package_json(tmp_path, dependencies={"zip": "npm:7zip-bin"}))
    assert found.entries == {"npm": ["7zip-bin"]}


@pytest.mark.parametrize("spec", ["catalog:", "catalog:react18"])
def test_a_catalog_dependency_comes_from_the_registry(tmp_path, spec):
    found = read(package_json(tmp_path, dependencies={"react": spec}))
    assert found.entries == {"npm": ["react"]}


@pytest.mark.parametrize(
    "spec",
    ["file:../lib", "link:../lib", "workspace:*", "../lib", ".", "owner/repo#main",
     "github:owner/repo", "git+https://github.com/owner/repo.git", "https://example.com/pkg.tgz",
     "thing-1.0.0.tgz", "C:\\lib"],
)
def test_a_dependency_from_outside_the_registry_is_skipped(tmp_path, spec):
    found = read(package_json(tmp_path, dependencies={"thing": spec}))
    assert found.entries == {}
    assert found.skipped == [("thing", f"installed from `{spec}`, not npm registry")]


@pytest.mark.parametrize(
    "name, spec, package",
    [("bad", "npm:@scope", "@scope"), ("has space", "^1", "has space"), ("@nope", "^1", "@nope")],
)
def test_what_is_not_a_package_name_is_skipped(tmp_path, name, spec, package):
    found = read(package_json(tmp_path, dependencies={name: spec}))
    assert found.entries == {}
    assert found.skipped == [(name, f"`{package}` is not an npm package name")]


def test_credentials_in_a_dependency_are_never_shown(tmp_path):
    spec = "git+https://user:ghp_SECRET@github.com/owner/repo.git"
    found = read(package_json(tmp_path, dependencies={"thing": spec}))
    assert "ghp_SECRET" not in repr(found.skipped)
    assert found.skipped == [
        ("thing", "installed from `git+https://github.com/owner/repo.git`, not npm registry")
    ]


def test_a_package_json_that_is_not_json_is_an_error(tmp_path):
    path = tmp_path / "package.json"
    path.write_text("{ nope", encoding="utf-8")
    with pytest.raises(ConfigError, match="is not valid JSON"):
        read(path)


def test_a_package_json_without_dependencies_finds_nothing(tmp_path):
    assert read(package_json(tmp_path)).entries == {}

# composer.json

def composer_json(tmp_path, **sections) -> Path:
    path = tmp_path / "composer.json"
    path.write_text(json.dumps({"name": "demo/app", **sections}), encoding="utf-8")
    return path


def test_composer_require_and_require_dev_are_read_once(tmp_path):
    path = composer_json(
        tmp_path,
        require={"monolog/monolog": "^3.0", "php": ">=8.1", "ext-json": "*"},
        **{"require-dev": {"phpunit/phpunit": "^10", "monolog/monolog": "^2"}},
    )
    found = read(path)
    assert found.entries == {"packagist": ["monolog/monolog", "phpunit/phpunit"]}
    assert found.skipped == [
        ("php", "provided by PHP or Composer, not a Packagist package"),
        ("ext-json", "provided by PHP or Composer, not a Packagist package"),
    ]


@pytest.mark.parametrize(
    "name",
    [
        "php",
        "PHP",
        "php-64bit",
        "php-ipv6",
        "php-zts",
        "php-debug",
        "ext-curl",
        "lib-curl",
        "composer",
        "composer-plugin-api",
        "composer-runtime-api",
        "hhvm",
    ],
)
def test_composer_platform_packages_are_skipped(tmp_path, name):
    found = read(composer_json(tmp_path, require={name: "*"}))
    assert found.entries == {}
    assert skipped(found) == [name]


def test_composer_non_packagist_repository_warns(tmp_path):
    path = composer_json(
        tmp_path,
        require={"acme/private": "^1.0"},
        repositories=[{"type": "vcs", "url": "https://github.com/acme/private"}],
    )
    found = read(path)
    assert found.entries == {"packagist": ["acme/private"]}
    assert found.warnings == [
        f"{path} also installs from vcs repository https://github.com/acme/private; "
        "a package from there is watched on Packagist, which may not be the same package"
    ]


def test_composer_packagist_disabled_skips_packages(tmp_path):
    path = composer_json(
        tmp_path,
        require={"acme/private": "^1.0", "php": ">=8.1"},
        repositories={"packagist.org": False},
    )
    found = read(path)
    assert found.entries == {}
    assert found.skipped == [
        ("acme/private", "packagist.org is disabled in composer.json"),
        ("php", "provided by PHP or Composer, not a Packagist package"),
    ]


def test_composer_packagist_disabled_in_list_form_skips_packages(tmp_path):
    path = composer_json(
        tmp_path,
        require={"acme/private": "^1.0"},
        repositories=[{"packagist.org": False}],
    )
    found = read(path)
    assert found.entries == {}
    assert found.skipped == [
        ("acme/private", "packagist.org is disabled in composer.json")
    ]


def test_a_composer_name_packagist_rejects_is_skipped_by_found_add(tmp_path):
    found = read(composer_json(tmp_path, require={"a..b/c": "^1.0"}))
    assert found.entries == {}
    assert found.skipped == [
        ("a..b/c", "`a..b/c` is not a package name, expected `vendor/package`")
    ]


def test_a_composer_json_that_is_not_json_is_an_error(tmp_path):
    path = tmp_path / "composer.json"
    path.write_text("{ nope", encoding="utf-8")
    with pytest.raises(ConfigError, match="is not valid JSON"):
        read(path)


def test_a_composer_json_without_dependencies_finds_nothing(tmp_path):
    assert read(composer_json(tmp_path)).entries == {}

# requirements.txt

def requirements(tmp_path, text: str, name: str = "requirements.txt") -> Path:
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_requirements_are_read_with_their_extras_markers_and_pins_dropped(tmp_path):
    path = requirements(
        tmp_path,
        "# pinned\n"
        "httpx[socks]>=0.27  # http client\n"
        "rich ; python_version >= '3.11'\n"
        "Django==5.0 \\\n"
        "    --hash=sha256:abc123\n"
        "\n"
        "packaging\t--config-settings=x=y\n",
    )
    assert read(path).entries == {"pypi": ["httpx", "rich", "Django", "packaging"]}


def test_two_spellings_of_one_project_are_one_entry(tmp_path):
    path = requirements(tmp_path, "typing_extensions\nTyping-Extensions>=4\n")
    assert read(path).entries == {"pypi": ["typing_extensions"]}


def test_included_files_are_followed_relative_to_the_file_and_only_once(tmp_path):
    requirements(tmp_path, "pytest\n-r ../requirements.txt\n", "requirements/dev.txt")
    path = requirements(tmp_path, "--requirement=requirements/dev.txt\nhttpx\n-rrequirements/dev.txt\n")
    assert read(path).entries == {"pypi": ["pytest", "httpx"]}


def test_options_and_constraints_add_nothing(tmp_path):
    path = requirements(
        tmp_path,
        "--index-url https://pypi.org/simple\n-c constraints.txt\n--pre\nhttpx\n",
    )
    found = read(path)
    assert found.entries == {"pypi": ["httpx"]}
    assert found.skipped == []


@pytest.mark.parametrize(
    "line, what",
    [
        ("-e git+https://github.com/owner/thing#egg=thing", "git+https://github.com/owner/thing#egg=thing"),
        ("--editable .", "."),
        ("thing @ https://example.com/thing-1.0.tar.gz", "thing"),
        ("./vendor/thing", "./vendor/thing"),
        ("thing-1.0-py3-none-any.whl", "thing-1.0-py3-none-any.whl"),
        ("${PACKAGE}", "${PACKAGE}"),
        ("-r https://example.com/requirements.txt", "https://example.com/requirements.txt"),
    ],
)
def test_what_does_not_come_from_pypi_is_skipped(tmp_path, line, what):
    found = read(requirements(tmp_path, line + "\n"))
    assert found.entries == {}
    assert skipped(found) == [what]


def test_a_missing_include_is_an_error(tmp_path):
    path = requirements(tmp_path, "-r nope.txt\n")
    with pytest.raises(ConfigError, match="cannot read .*nope.txt"):
        read(path)


def test_an_include_can_be_a_file_url(tmp_path):
    base = requirements(tmp_path, "httpx\n", "requirements/base.txt")
    path = requirements(tmp_path, f"-r {base.as_uri()}\nrich\n")
    assert read(path).entries == {"pypi": ["httpx", "rich"]}


def test_a_comment_ending_in_a_backslash_does_not_swallow_the_next_line(tmp_path):
    path = requirements(tmp_path, "# pinned for reasons \\\nhttpx\n  # indented \\\nrich\n")
    assert read(path).entries == {"pypi": ["httpx", "rich"]}


@pytest.mark.parametrize(
    "option, why",
    [
        ("--index-url https://private.example/simple", "installed from https://private.example/simple, not PyPI"),
        ("-i https://private.example/simple", "installed from https://private.example/simple, not PyPI"),
        ("--no-index", "pip is told not to use an index"),
    ],
)
def test_requirements_from_another_index_are_skipped_wherever_it_is_set(tmp_path, option, why):
    requirements(tmp_path, f"{option}\n", "requirements/index.txt")
    path = requirements(tmp_path, "internal-tool\n-r requirements/index.txt\n")
    found = read(path)
    assert found.entries == {}
    assert found.skipped == [("internal-tool", why)]


def test_the_pypi_index_named_outright_is_still_pypi(tmp_path):
    path = requirements(tmp_path, "-i https://private.example/simple\n--index-url=https://pypi.org/simple/\nhttpx\n")
    assert read(path).entries == {"pypi": ["httpx"]}


def test_an_extra_index_is_a_warning_and_its_packages_are_still_added(tmp_path):
    path = requirements(tmp_path, "--extra-index-url https://download.pytorch.org/whl/cu121\ntorch\n")
    found = read(path)
    assert found.entries == {"pypi": ["torch"]}
    assert found.warnings == [
        f"{path} also installs from https://download.pytorch.org/whl/cu121; a package from "
        "there is watched on PyPI, which may not be the same package"
    ]


@pytest.mark.parametrize(
    "line",
    [
        "thing @ git+https://user:ghp_SECRET@github.com/owner/thing.git",
        "-e git+https://ghp_SECRET@github.com/owner/thing#egg=thing",
        "-r https://user:ghp_SECRET@example.com/requirements.txt",
        "--extra-index-url https://user:ghp_SECRET@private.example/simple",
        "-i https://ghp_SECRET@private.example/simple\nthing",
    ],
)
def test_credentials_in_a_url_are_never_shown(tmp_path, line):
    found = read(requirements(tmp_path, line + "\n"))
    assert "ghp_SECRET" not in repr((found.skipped, found.warnings))
    assert found.skipped or found.warnings


def test_a_skip_is_reported_once_however_many_files_list_it(tmp_path):
    requirements(tmp_path, "-e .\n", "requirements/base.txt")
    path = requirements(tmp_path, "-e .\n-r requirements/base.txt\n")
    found = Found()
    read_file(path, found)
    read_file(tmp_path / "requirements/base.txt", found)
    assert found.skipped == [(".", "an editable install, not from PyPI")]

# pyproject.toml

def pyproject(tmp_path, text: str) -> Path:
    path = tmp_path / "pyproject.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_dependencies_extras_and_groups_are_read_once_without_the_project_itself(tmp_path):
    path = pyproject(
        tmp_path,
        "[build-system]\n"
        'requires = ["hatchling"]\n'
        "[project]\n"
        'name = "Demo_App"\n'
        'dependencies = ["httpx[socks]>=0.27", "rich ; python_version >= \'3.11\'"]\n'
        "[project.optional-dependencies]\n"
        'test = ["pytest>=8", "HTTPX"]\n'
        'all = ["demo-app[test]"]\n'
        "[dependency-groups]\n"
        'dev = ["ruff", {include-group = "lint"}]\n'
        'lint = ["mypy"]\n',
    )
    found = read(path)
    assert found.entries == {"pypi": ["httpx", "rich", "pytest", "ruff", "mypy"]}
    assert found.skipped == []
    assert found.warnings == []


def test_a_pyproject_without_dependencies_finds_nothing(tmp_path):
    found = read(pyproject(tmp_path, '[tool.ruff]\nline-length = 100\n'))
    assert (found.entries, found.skipped, found.warnings) == ({}, [], [])


def test_a_direct_reference_is_skipped(tmp_path):
    path = pyproject(
        tmp_path,
        '[project]\ndependencies = ["thing @ git+https://github.com/owner/thing", "httpx"]\n',
    )
    found = read(path)
    assert found.entries == {"pypi": ["httpx"]}
    assert found.skipped == [("thing", "installed from git+https://github.com/owner/thing, not PyPI")]


@pytest.mark.parametrize(
    "source, why",
    [
        ('{ git = "https://github.com/owner/thing" }', "installed from https://github.com/owner/thing, not PyPI"),
        ('{ path = "../thing", editable = true }', "installed from ../thing, not PyPI"),
        ('{ url = "https://example.com/thing-1.0.tar.gz" }', "installed from https://example.com/thing-1.0.tar.gz, not PyPI"),
        ("{ workspace = true }", "a workspace member, not from PyPI"),
        ('{ index = "private" }', "installed from https://private.example/simple, not PyPI"),
        ('{ index = "missing" }', "installed from uv index `missing`, not PyPI"),
        ('[{ index = "pypi", marker = "sys_platform == \'darwin\'" }, { path = "../thing" }]',
         "installed from ../thing, not PyPI"),
    ],
)
def test_what_uv_gets_from_elsewhere_is_skipped(tmp_path, source, why):
    path = pyproject(
        tmp_path,
        '[project]\ndependencies = ["Thing", "httpx"]\n'
        f"[tool.uv.sources]\nthing = {source}\n"
        '[[tool.uv.index]]\nname = "private"\nurl = "https://private.example/simple"\nexplicit = true\n'
        '[[tool.uv.index]]\nname = "pypi"\nurl = "https://pypi.org/simple"\nexplicit = true\n',
    )
    found = read(path)
    assert found.entries == {"pypi": ["httpx"]}
    assert found.skipped == [("Thing", why)]
    assert found.warnings == []


@pytest.mark.parametrize(
    "uv",
    [
        '[[tool.uv.index]]\nurl = "https://private.example/simple"\ndefault = true\n',
        "[tool.uv]\nindex-url = \"https://private.example/simple\"\n",
    ],
    ids=["index", "index-url"],
)
def test_requirements_are_skipped_when_uv_default_index_is_not_pypi(tmp_path, uv):
    path = pyproject(tmp_path, '[project]\ndependencies = ["internal-tool"]\n' + uv)
    found = read(path)
    assert found.entries == {}
    assert found.skipped == [("internal-tool", "installed from https://private.example/simple, not PyPI")]


def test_uv_told_not_to_use_an_index_skips_everything(tmp_path):
    path = pyproject(tmp_path, '[project]\ndependencies = ["httpx"]\n[tool.uv]\nno-index = true\n')
    assert read(path).skipped == [("httpx", "uv is told not to use an index")]


def test_another_uv_index_is_a_warning_and_its_packages_are_still_added(tmp_path):
    path = pyproject(
        tmp_path,
        '[project]\ndependencies = ["torch"]\n'
        '[[tool.uv.index]]\nname = "pytorch"\nurl = "https://download.pytorch.org/whl/cu121"\n'
        '[[tool.uv.index]]\nname = "pinned-only"\nurl = "https://private.example/simple"\nexplicit = true\n'
        '[[tool.uv.index]]\nurl = "https://pypi.org/simple"\ndefault = true\n',
    )
    found = read(path)
    assert found.entries == {"pypi": ["torch"]}
    assert found.warnings == [
        f"{path} also installs from https://download.pytorch.org/whl/cu121; a package from "
        "there is watched on PyPI, which may not be the same package"
    ]


def test_dynamic_dependencies_and_poetry_tables_are_warned_about(tmp_path):
    path = pyproject(
        tmp_path,
        '[project]\nname = "demo"\ndynamic = ["version", "dependencies", "optional-dependencies"]\n'
        '[tool.poetry.dependencies]\npython = "^3.11"\nrequests = "^2"\n',
    )
    found = read(path)
    assert found.entries == {}
    assert found.warnings == [
        f"{path} leaves its dependencies and optional-dependencies to the build backend "
        "(`dynamic`), so they are not read",
        f"{path} lists dependencies under [tool.poetry], which are not read",
    ]


def test_credentials_in_a_uv_url_are_never_shown(tmp_path):
    path = pyproject(
        tmp_path,
        '[project]\ndependencies = ["thing", "other"]\n'
        '[tool.uv.sources]\nthing = { git = "https://ghp_SECRET@github.com/owner/thing" }\n'
        '[[tool.uv.index]]\nurl = "https://user:ghp_SECRET@private.example/simple"\n',
    )
    found = read(path)
    assert "ghp_SECRET" not in repr((found.skipped, found.warnings))
    assert found.skipped and found.warnings


def test_a_pyproject_that_is_not_toml_is_an_error(tmp_path):
    with pytest.raises(ConfigError, match="is not valid TOML"):
        read(pyproject(tmp_path, "[project\n"))


def test_entries_of_the_wrong_type_are_ignored(tmp_path):
    path = pyproject(
        tmp_path,
        'project = "nope"\n[dependency-groups]\ndev = "ruff"\nlint = ["mypy", 3]\n'
        "[tool.uv]\nsources = 1\nindex = [1, { url = 2 }]\n",
    )
    assert read(path).entries == {"pypi": ["mypy"]}

# Cargo.toml

def cargo_toml(tmp_path, text: str) -> Path:
    path = tmp_path / "Cargo.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_dependency_sections_are_read_once(tmp_path):
    path = cargo_toml(
        tmp_path,
        "[dependencies]\n"
        'serde = "1"\n'
        "[dev-dependencies]\n"
        'tempfile = "3"\n'
        "[build-dependencies]\n"
        'cc = "1"\n'
        "[target.'cfg(unix)'.dependencies]\n"
        'libc = "0.2"\n'
        "[target.'cfg(windows)'.dev-dependencies]\n"
        'winapi = "0.3"\n'
        "[workspace.dependencies]\n"
        'anyhow = "1"\n',
    )
    found = read(path)
    assert found.entries == {"crates": ["serde", "tempfile", "cc", "libc", "winapi", "anyhow"]}
    assert found.skipped == []
    assert found.warnings == []


def test_cargo_underscore_dependency_sections_are_read(tmp_path):
    path = cargo_toml(
        tmp_path,
        "[dev_dependencies]\n"
        'tempfile = "3"\n'
        "[build_dependencies]\n"
        'cc = "1"\n'
        "[target.'cfg(unix)'.dev_dependencies]\n"
        'libc = "0.2"\n'
        "[target.'cfg(unix)'.build_dependencies]\n"
        'pkg-config = "0.3"\n',
    )
    found = read(path)
    assert found.entries == {"crates": ["tempfile", "cc", "libc", "pkg-config"]}
    assert found.skipped == []
    assert found.warnings == []


def test_an_alias_watches_the_crate_it_installs(tmp_path):
    path = cargo_toml(
        tmp_path,
        "[dependencies]\n"
        'serde_json = { version = "1", package = "serde-json" }\n'
        '[target."cfg(unix)".dependencies]\n'
        'libc = { version = "0.2", package = "rustix" }\n',
    )
    found = read(path)
    assert found.entries == {"crates": ["serde-json", "rustix"]}
    assert found.skipped == []


def test_a_dependency_listed_twice_is_added_once(tmp_path):
    path = cargo_toml(
        tmp_path,
        "[dependencies]\n"
        'serde = "1"\n'
        "[dev-dependencies]\n"
        'serde = "1"\n',
    )
    found = read(path)
    assert found.entries == {"crates": ["serde"]}
    assert found.skipped == []


@pytest.mark.parametrize(
    "dep, why",
    [
        ('thing = { path = "../thing" }', "installed from `../thing`, not crates.io"),
        (
            'thing = { git = "https://github.com/owner/thing" }',
            "installed from `https://github.com/owner/thing`, not crates.io",
        ),
        ('thing = { version = "1", registry = "sparse" }', "installed from registry `sparse`, not crates.io"),
    ],
)
def test_a_cargo_dependency_from_outside_the_registry_is_skipped(tmp_path, dep, why):
    path = cargo_toml(tmp_path, f"[dependencies]\n{dep}\n")
    found = read(path)
    assert found.entries == {}
    assert found.skipped == [("thing", why)]


def test_a_dependency_that_is_not_a_name_or_table_is_skipped(tmp_path):
    path = cargo_toml(tmp_path, "[dependencies]\nthing = 3\n")
    found = read(path)
    assert found.entries == {}
    assert found.skipped == [("thing", "a dependency that isn't a name or table")]


def test_a_crate_name_that_no_source_accepts_is_skipped(tmp_path):
    path = cargo_toml(tmp_path, '[dependencies]\n"has space" = "1"\n')
    found = read(path)
    assert found.entries == {}
    assert found.skipped == [("has space", "`has space` is not a crate name")]


def test_a_dependency_from_the_crates_io_registry_is_watched(tmp_path):
    path = cargo_toml(
        tmp_path,
        '[dependencies]\n'
        'thing = { version = "1", registry = "crates-io" }\n',
    )
    found = read(path)
    assert found.entries == {"crates": ["thing"]}
    assert found.skipped == []


def test_a_cargo_toml_that_is_not_toml_is_an_error(tmp_path):
    with pytest.raises(ConfigError, match="is not valid TOML"):
        read(cargo_toml(tmp_path, "[dependencies\n"))


def test_a_cargo_toml_without_dependencies_finds_nothing(tmp_path):
    found = read(cargo_toml(tmp_path, "[workspace]\nmembers = ['crates']\n"))
    assert (found.entries, found.skipped, found.warnings) == ({}, [], [])


@pytest.mark.parametrize(
    "patch, why",
    [
        ('thing = { path = "../thing" }', "installed from `../thing`, not crates.io"),
        (
            'thing = { git = "https://github.com/owner/thing" }',
            "installed from `https://github.com/owner/thing`, not crates.io",
        ),
    ],
)
def test_a_crate_patched_away_from_crates_io_is_not_watched(tmp_path, patch, why):
    path = cargo_toml(
        tmp_path,
        "[dependencies]\n"
        'thing = "1"\n'
        'other = "1"\n'
        "[patch.crates-io]\n"
        f"{patch}\n",
    )
    found = read(path)
    assert found.entries == {"crates": ["other"]}
    assert found.skipped == [("thing", why)]
    assert found.warnings == []


def test_a_renamed_crate_patched_by_its_real_name_is_not_watched(tmp_path):
    path = cargo_toml(
        tmp_path,
        "[dependencies]\n"
        'alias = { version = "1", package = "thing" }\n'
        "[patch.crates-io]\n"
        'thing = { git = "https://github.com/owner/thing" }\n',
    )
    found = read(path)
    assert found.entries == {}
    assert found.skipped == [("thing", "installed from `https://github.com/owner/thing`, not crates.io")]


def test_a_patch_alone_is_not_a_dependency(tmp_path):
    path = cargo_toml(
        tmp_path,
        "[patch.crates-io]\n"
        'thing = { git = "https://github.com/owner/thing" }\n',
    )
    found = read(path)
    assert (found.entries, found.skipped, found.warnings) == ({}, [], [])


def test_a_workspace_dependency_from_git_is_not_watched_when_inherited(tmp_path):
    path = cargo_toml(
        tmp_path,
        "[workspace.dependencies]\n"
        'thing = { git = "https://github.com/owner/thing" }\n'
        "[dependencies]\n"
        "thing = { workspace = true }\n",
    )
    found = read(path)
    assert found.entries == {}
    assert found.skipped == [("thing", "installed from `https://github.com/owner/thing`, not crates.io")]



# Brewfile

def test_formulae_and_casks_are_read_as_brew_bundle_dump_writes_them(tmp_path):
    path = tmp_path / "Brewfile"
    path.write_text(
        'tap "homebrew/bundle"\n'
        'brew "wget"\n'
        "brew 'python@3.12', restart_service: true\n"
        'brew("homebrew/core/jq")\n'
        '# brew "commented-out"\n'
        'cask_args appdir: "~/Applications"\n'
        'cask "firefox"\n'
        'cask "homebrew/cask/iterm2", greedy: true\n'
        'brew "wget" if OS.mac?\n',
        encoding="utf-8",
    )
    found = read(path)
    assert found.entries == {
        "homebrew": ["wget", "python@3.12", "jq", "cask:firefox", "cask:iterm2"]
    }
    assert found.skipped == []


def test_what_no_source_watches_is_skipped_with_why(tmp_path):
    path = tmp_path / "Brewfile"
    path.write_text(
        'brew "someone/tap/tool"\nmas "Xcode", id: 497799835\nvscode "ms-python.python"\n',
        encoding="utf-8",
    )
    found = read(path)
    assert found.entries == {}
    assert found.skipped[0][0] == "someone/tap/tool"
    assert "third-party tap" in found.skipped[0][1]
    assert found.skipped[1:] == [
        ("mas Xcode", "no source watches `mas` entries"),
        ("vscode ms-python.python", "no source watches `vscode` entries"),
    ]


def test_ruby_that_is_not_a_brewfile_entry_is_ignored(tmp_path):
    path = tmp_path / "Brewfile"
    path.write_text(
        'require "json"\nputs "hello"\nsystem "true"\ncargo "ripgrep"\nbrew "wget"\n',
        encoding="utf-8",
    )
    found = read(path)
    assert found.entries == {"homebrew": ["wget"]}
    assert found.skipped == [("cargo ripgrep", "no source watches `cargo` entries")]

# Gemfile

def gemfile(tmp_path, text: str) -> Path:
    path = tmp_path / "Gemfile"
    path.write_text(text, encoding="utf-8")
    return path


def test_gems_are_read_with_versions_options_and_groups(tmp_path):
    path = gemfile(
        tmp_path,
        'source "https://rubygems.org"\n'
        'gem "rails", "~> 7.0"\n'
        "gem 'pg', '>= 0.18', '< 2.0'\n"
        'gem "bcrypt", require: false\n'
        'gem("puma", ">= 5")\n'
        "group :development, :test do\n"
        '  gem "rspec-rails"\n'
        '  gem "factory_bot_rails", require: false\n'
        "end\n"
        '# gem "commented-out"\n'
        'gem "quiet" # git: "https://example.com/not-an-option"\n',
    )
    assert read(path).entries == {
        "rubygems": ["rails", "pg", "bcrypt", "puma", "rspec-rails", "factory_bot_rails", "quiet"]
    }


@pytest.mark.parametrize(
    "options, why",
    [
        ('git: "https://github.com/owner/thing"', "installed from https://github.com/owner/thing, not rubygems.org"),
        ('github: "owner/thing"', "installed from https://github.com/owner/thing, not rubygems.org"),
        ('path: "../thing"', "installed from ../thing, not rubygems.org"),
        ('source: "https://gems.example.com"', "installed from https://gems.example.com, not rubygems.org"),
        (':git => "https://github.com/owner/thing"', "installed from https://github.com/owner/thing, not rubygems.org"),
    ],
)
def test_gems_from_elsewhere_are_skipped(tmp_path, options, why):
    found = read(gemfile(tmp_path, f'gem "thing", "~> 1", {options}\n'))
    assert found.entries == {}
    assert found.skipped == [("thing", why)]


def test_a_source_block_only_covers_the_gems_inside_it(tmp_path):
    path = gemfile(
        tmp_path,
        'source "https://rubygems.org"\n'
        'source "https://gems.example.com" do\n'
        '  gem "private"\n'
        "  group :test do\n"
        '    gem "private-test"\n'
        "  end\n"
        '  if RUBY_VERSION >= "3.0"\n'
        '    gem "private-new"\n'
        "  end\n"
        '  gem "also-private"\n'
        "end\n"
        'gem "public"\n',
    )
    found = read(path)
    assert found.entries == {"rubygems": ["public"]}
    assert found.skipped == [
        ("private", "installed from https://gems.example.com, not rubygems.org"),
        ("private-test", "installed from https://gems.example.com, not rubygems.org"),
        ("private-new", "installed from https://gems.example.com, not rubygems.org"),
        ("also-private", "installed from https://gems.example.com, not rubygems.org"),
    ]


def test_git_path_and_github_blocks_skip_the_gems_inside(tmp_path):
    path = gemfile(
        tmp_path,
        'source "https://rubygems.org"\n'
        'git "https://github.com/owner/thing.git" do\n'
        '  gem "thing"\n'
        "  group :test do\n"
        '    gem "thing-test"\n'
        "  end\n"
        "end\n"
        'path "../local" do\n'
        '  gem "local"\n'
        "end\n"
        "github 'owner/another', branch: 'main' do\n"
        '  gem "another"\n'
        "end\n"
        'gem "public"\n',
    )
    found = read(path)
    assert found.entries == {"rubygems": ["public"]}
    assert found.skipped == [
        ("thing", "installed from https://github.com/owner/thing.git, not rubygems.org"),
        ("thing-test", "installed from https://github.com/owner/thing.git, not rubygems.org"),
        ("local", "installed from ../local, not rubygems.org"),
        ("another", "installed from https://github.com/owner/another, not rubygems.org"),
    ]


def test_a_gemspec_line_warns_that_its_dependencies_are_not_read(tmp_path):
    path = gemfile(
        tmp_path,
        'gemspec\n'
        'gemspec name: "demo"\n'
        'gem "public"\n',
    )
    found = read(path)
    assert found.entries == {"rubygems": ["public"]}
    assert found.warnings == [f"{path} uses a `gemspec`, whose dependencies are not read"]


def test_brace_blocks_cover_the_gems_on_the_same_line(tmp_path):
    path = gemfile(
        tmp_path,
        'source "https://rubygems.org"\n'
        'source("https://gems.example.com") { gem "private" }\n'
        'source("https://rubygems.org") { gem "public" }\n'
        'git "https://github.com/owner/thing.git" { gem "thing" }\n'
        'group :test { gem "grouped" }\n'
        'gem "after"\n',
    )
    found = read(path)
    assert found.entries == {"rubygems": ["public", "grouped", "after"]}
    assert found.skipped == [
        ("private", "installed from https://gems.example.com, not rubygems.org"),
        ("thing", "installed from https://github.com/owner/thing.git, not rubygems.org"),
    ]


def test_a_brace_block_spanning_lines_only_covers_the_gems_inside_it(tmp_path):
    path = gemfile(
        tmp_path,
        'source "https://gems.example.com" {\n'
        '  gem "private"\n'
        "  group :test {\n"
        '    gem "private-test"\n'
        "  }\n"
        '  gem "also-private"\n'
        "}\n"
        'gem "public"\n',
    )
    found = read(path)
    assert found.entries == {"rubygems": ["public"]}
    assert found.skipped == [
        ("private", "installed from https://gems.example.com, not rubygems.org"),
        ("private-test", "installed from https://gems.example.com, not rubygems.org"),
        ("also-private", "installed from https://gems.example.com, not rubygems.org"),
    ]


def test_a_one_line_if_keeps_the_gem_inside_it(tmp_path):
    path = gemfile(
        tmp_path,
        'source "https://gems.example.com" do\n'
        '  if RUBY_VERSION >= "3.0" then gem "private" end\n'
        '  gem "also-private"\n'
        "end\n"
        'if RUBY_VERSION >= "3.0" then gem "public" end\n'
        'gem "after"\n',
    )
    found = read(path)
    assert found.entries == {"rubygems": ["public", "after"]}
    assert found.skipped == [
        ("private", "installed from https://gems.example.com, not rubygems.org"),
        ("also-private", "installed from https://gems.example.com, not rubygems.org"),
    ]


def test_a_gem_source_line_applies_to_the_gems_after_it(tmp_path):
    path = gemfile(
        tmp_path,
        'gem "first"\n'
        'source "https://gems.example.com"\n'
        'gem "second"\n'
        'source "https://rubygems.org"\n'
        'gem "third"\n',
    )
    found = read(path)
    assert found.entries == {"rubygems": ["first", "third"]}
    assert found.skipped == [
        ("second", "installed from https://gems.example.com, not rubygems.org")
    ]


def test_a_gem_naming_rubygems_is_added_even_under_another_source(tmp_path):
    path = gemfile(
        tmp_path,
        'source "https://gems.example.com" do\n'
        '  gem "thing", source: "https://rubygems.org"\n'
        "end\n",
    )
    assert read(path).entries == {"rubygems": ["thing"]}


def test_a_gem_listed_twice_is_watched_once(tmp_path):
    path = gemfile(tmp_path, 'gem "rails"\ngroup :test do\n  gem "rails"\nend\n')
    assert read(path).entries == {"rubygems": ["rails"]}


def test_credentials_in_a_gem_source_are_never_shown(tmp_path):
    path = gemfile(tmp_path, 'gem "thing", git: "https://user:ghp_SECRET@github.com/owner/thing"\n')
    found = read(path)
    assert "ghp_SECRET" not in repr(found.skipped)
    assert found.skipped == [
        ("thing", "installed from https://github.com/owner/thing, not rubygems.org")
    ]


def test_eval_gemfile_warns_that_its_dependencies_are_not_read(tmp_path):
    path = gemfile(
        tmp_path,
        'source "https://rubygems.org"\n'
        'gem "rack"\n'
        'eval_gemfile "Gemfile.local"\n',
    )
    found = read(path)
    assert found.entries == {"rubygems": ["rack"]}
    assert found.warnings == [f"{path} uses `eval_gemfile`, whose dependencies are not read"]


def test_multiline_gem_options_are_kept_together(tmp_path):
    path = gemfile(
        tmp_path,
        'source "https://rubygems.org"\n'
        'gem "rails", # wrapped option\n'
        '  github: "rails/rails"\n'
        'gem "sidekiq",\n'
        '  "~> 7.0",\n'
        '  git: "https://github.com/sidekiq/sidekiq.git"\n'
        'gem "puma",\n'
        '  "~> 6.0"\n',
    )
    found = read(path)
    assert found.entries == {"rubygems": ["puma"]}
    assert found.skipped == [
        ("rails", "installed from https://github.com/rails/rails, not rubygems.org"),
        ("sidekiq", "installed from https://github.com/sidekiq/sidekiq.git, not rubygems.org"),
    ]


def test_gemfile_gist_bitbucket_and_custom_git_source_are_skipped(tmp_path):
    path = gemfile(
        tmp_path,
        'source "https://rubygems.org"\n'
        'git_source(:gitlab) { |repo| "https://gitlab.com/#{repo}.git" }\n'
        'gem "public"\n'
        'gem "from-gist", gist: "4815162342"\n'
        'gem "from-bb", bitbucket: "team/repo"\n'
        'gem "from-gl", gitlab: "me/x"\n'
        'gitlab "me/y" do\n'
        '  gem "from-gl-block"\n'
        "end\n",
    )
    found = read(path)
    assert found.entries == {"rubygems": ["public"]}
    assert found.skipped == [
        ("from-gist", "installed from https://gist.github.com/4815162342, not rubygems.org"),
        ("from-bb", "installed from https://bitbucket.org/team/repo, not rubygems.org"),
        ("from-gl", "installed from git source `gitlab` (`me/x`), not rubygems.org"),
        ("from-gl-block", "installed from git source `gitlab` (`me/y`), not rubygems.org"),
    ]

# OPML

OPML = """<?xml version="1.0" encoding="UTF-8"?>
<opml version="2.0">
  <head><title>Subscriptions</title></head>
  <body>
    <outline text="Code" title="Code">
      <outline type="rss" text="neovim releases" xmlUrl="https://github.com/neovim/neovim/releases.atom" htmlUrl="https://github.com/neovim/neovim/releases"/>
      <outline type="rss" text="Rust Blog" xmlUrl="https://blog.rust-lang.org/feed.xml"/>
    </outline>
    <outline text="Videos">
      <outline type="rss" text="NASA" xmlUrl="https://www.youtube.com/feeds/videos.xml?channel_id=UCLA_DiR1FfKNvjuUpBHmylQ"/>
      <outline type="rss" text="A playlist" xmlUrl="https://www.youtube.com/feeds/videos.xml?playlist_id=PLrAXtmErZgOeiKm4sgNOknGvNjby9efdf"/>
    </outline>
    <outline type="rss" text="TF2" xmlUrl="https://store.steampowered.com/feeds/news/app/440/"/>
    <outline type="rss" text="No ending" xmlUrl="https://example.com/blog"/>
    <outline type="rss" text="JSON Feed" xmlUrl="https://example.com/feed.json"/>
    <outline text="A folder with no feeds"/>
  </body>
</opml>
"""


def opml(tmp_path, text: str = OPML, encoding: str = "utf-8") -> Path:
    path = tmp_path / "subscriptions.opml"
    path.write_bytes(text.encode(encoding))
    return path


def test_each_feed_goes_under_the_source_made_for_it(tmp_path):
    found = read(opml(tmp_path))
    assert found.entries == {
        "feed": [
            "https://blog.rust-lang.org/feed.xml",
            "https://example.com/blog",
            "https://example.com/feed.json",
        ],
        "youtube": [
            "UCLA_DiR1FfKNvjuUpBHmylQ",
            "https://www.youtube.com/playlist?list=PLrAXtmErZgOeiKm4sgNOknGvNjby9efdf",
        ],
        "steam": ["https://store.steampowered.com/feeds/news/app/440/"],
        "git": ["neovim/neovim"],
    }
    assert found.skipped == []


def test_a_github_repos_feeds_are_one_git_entry_watching_each(tmp_path):
    feeds = "".join(
        f'<outline xmlUrl="https://github.com/{path}"/>'
        for path in (
            "o/r/releases.atom", "o/r/tags.atom", "o/r/releases.atom",
            "x/y/commits/release/1.x.atom", "u/v/issues.atom",
        )
    )
    found = read(opml(tmp_path, f"<opml><body>{feeds}</body></opml>"))
    assert found.entries == {
        "feed": ["https://github.com/u/v/issues.atom"],
        "git": [
            {"repo": "o/r", "watch": ["releases", "tags"]},
            {"repo": "x/y", "watch": ["commits"], "branch": "release/1.x"},
        ],
    }


def test_a_feed_listed_twice_is_added_once(tmp_path):
    feed = '<outline xmlUrl="https://blog.rust-lang.org/feed.xml"/>'
    path = opml(tmp_path, f"<opml><body>{feed}<outline text='Again'>{feed}</outline></body></opml>")
    assert read(path).entries == {"feed": ["https://blog.rust-lang.org/feed.xml"]}


def test_the_url_attribute_is_read_in_any_case(tmp_path):
    path = opml(tmp_path, '<opml><body><outline xmlurl=" https://a.example/rss.xml "/>'
                          '<outline xmlURL="https://b.example/atom.xml"/></body></opml>')
    assert read(path).entries == {"feed": ["https://a.example/rss.xml", "https://b.example/atom.xml"]}


def test_the_file_encoding_is_followed(tmp_path):
    text = '<?xml version="1.0" encoding="ISO-8859-1"?><opml><body><outline text="Café" xmlUrl="https://café.example/rss"/></body></opml>'
    assert read(opml(tmp_path, text, "iso-8859-1")).entries == {"feed": ["https://café.example/rss"]}


def test_an_address_that_is_not_http_is_skipped(tmp_path):
    path = opml(tmp_path, '<opml><body><outline xmlUrl="feed://example.com/rss.xml"/></body></opml>')
    found = read(path)
    assert found.entries == {}
    assert found.skipped == [("feed://example.com/rss.xml", "`feed://example.com/rss.xml` is not an http(s) feed URL")]


def test_a_feed_url_with_credentials_is_not_shown(tmp_path):
    path = opml(tmp_path, '<opml><body><outline xmlUrl="ftp://user:secret@example.com/rss.xml"/></body></opml>')
    found = read(path)
    assert "secret" not in repr(found.skipped)


@pytest.mark.parametrize(
    "text, error",
    [("not xml at all", "it is not OPML"), ("<rss><channel/></rss>", "expected an <opml> document, found <rss>")],
)
def test_a_file_that_is_not_opml_says_so(tmp_path, text, error):
    with pytest.raises(ConfigError, match=error):
        read(opml(tmp_path, text))


def test_an_itch_devlog_is_its_game(tmp_path):
    path = opml(tmp_path, '<opml><body><outline xmlUrl="https://hempuli.itch.io/baba-is-you/devlog.rss"/></body></opml>')
    assert read(path).entries == {"itch": ["https://hempuli.itch.io/baba-is-you"]}


def test_an_old_username_feed_stays_a_feed(tmp_path):
    url = "https://www.youtube.com/feeds/videos.xml?user=NASAtelevision"
    path = opml(tmp_path, f'<opml><body><outline xmlUrl="{url}"/></body></opml>')
    assert read(path).entries == {"feed": [url]}

# what a file is

@pytest.mark.parametrize(
    "name, kind",
    [
        ("package.json", "package.json"),
        ("composer.json", "composer.json"),
        ("Brewfile", "Brewfile"),
        (".Brewfile", "Brewfile"),
        ("work.Brewfile", "Brewfile"),
        ("requirements.txt", "requirements.txt"),
        ("requirements-dev.txt", "requirements.txt"),
        ("dev-requirements.txt", "requirements.txt"),
        ("requirements.in", "requirements.txt"),
        ("requirements/base.txt", "requirements.txt"),
        ("pyproject.toml", "pyproject.toml"),
        ("go.mod", "go.mod"),
        ("cargo.toml", "Cargo.toml"),
        ("Cargo.toml", "Cargo.toml"),
        ("Gemfile", "Gemfile"),
        ("gems.rb", "Gemfile"),
        ("subscriptions.opml", "OPML"),
        ("Feeds.OPML", "OPML"),
    ],
)
def test_a_file_is_known_by_its_name(tmp_path, name, kind):
    assert file_kind(tmp_path / name) == kind


@pytest.mark.parametrize("name", ["deps.json", "Brewfile.lock.json", "notes.txt", "constraints.txt"])
def test_a_file_named_otherwise_needs_a_format(tmp_path, name):
    with pytest.raises(ConfigError, match=r"name with --format \(package.json \| composer.json \| requirements.txt \| pyproject.toml \| go.mod \| Cargo.toml \| Brewfile \| Gemfile \| OPML \| winget\)"):
        file_kind(tmp_path / name)


def test_format_reads_a_file_named_otherwise(tmp_path):
    path = tmp_path / "base.pip"
    path.write_text("httpx\n", encoding="utf-8")
    assert read(path, "requirements.txt").entries == {"pypi": ["httpx"]}


def test_format_leaves_a_file_it_knows_by_name_alone(tmp_path):
    path = package_json(tmp_path, dependencies={"express": "^4"})
    assert read(path, "requirements.txt").entries == {"npm": ["express"]}


def test_a_missing_file_says_so(tmp_path):
    with pytest.raises(ConfigError, match="no file at"):
        read(tmp_path / "package.json")


@pytest.mark.skipif(not os.path.isdir("/dev/fd"), reason="needs /dev/fd")
def test_a_pipe_is_read_with_a_format():
    read_end, write_end = os.pipe()
    os.write(write_end, b"httpx==0.27.0\nrich==13.7.1\n")
    os.close(write_end)
    try:
        found = read(Path(f"/dev/fd/{read_end}"), "requirements.txt")
    finally:
        os.close(read_end)
    assert found.entries == {"pypi": ["httpx", "rich"]}

# CLI


@pytest.fixture
def config(tmp_path):
    path = tmp_path / "youpdated.yaml"
    path.write_text(EXAMPLE_CONFIG, encoding="utf-8")
    return path


@pytest.fixture
def project(tmp_path):
    folder = tmp_path / "project"
    folder.mkdir()
    (folder / "package.json").write_text(
        json.dumps({"dependencies": {"express": "^4", "react": "^18", "local": "file:../local"}}),
        encoding="utf-8",
    )
    (folder / "requirements.txt").write_text("httpx\nrich\n", encoding="utf-8")
    (folder / "Brewfile").write_text('brew "jq"\ncask "firefox"\n', encoding="utf-8")
    return folder


def files(project: Path) -> list[str]:
    return [str(project / name) for name in ("package.json", "requirements.txt", "Brewfile")]


def test_import_adds_what_is_new_under_each_source(config, project, capsys):
    assert main(["import", "-c", str(config), *files(project)]) == 0
    sources = load_config(config).sources
    assert sources["npm"] == ["express", "@types/node", "react"]
    assert sources["pypi"] == ["httpx", "youpdated", "rich"]
    assert sources["homebrew"] == ["wget", "cask:firefox", "jq"]

    out = capsys.readouterr().out
    assert "Skipped local" in out
    assert "Already watching express under npm" in out
    assert "Already watching cask:firefox under homebrew" in out
    assert "Added react under npm" in out
    assert "Added rich under pypi" in out and "Added jq under homebrew" in out


def test_importing_again_changes_nothing(config, project, capsys):
    assert main(["import", "-c", str(config), *files(project)]) == 0
    written = config.read_text(encoding="utf-8")
    capsys.readouterr()

    assert main(["import", "-c", str(config), *files(project)]) == 0
    assert config.read_text(encoding="utf-8") == written
    out = capsys.readouterr().out
    assert "Already watching express, react under npm" in out
    assert "Added" not in out


def test_a_file_with_nothing_to_watch_says_so(config, tmp_path, capsys):
    path = package_json(tmp_path, dependencies={"local": "file:../local"})
    assert main(["import", "-c", str(config), str(path)]) == 0
    assert "Nothing to watch in these files" in capsys.readouterr().out
    assert config.read_text(encoding="utf-8") == EXAMPLE_CONFIG


# go.mod


def go_mod(tmp_path, text: str) -> Path:
    path = tmp_path / "go.mod"
    path.write_text(text, encoding="utf-8")
    return path


def test_go_mod_require_lines_and_blocks_are_read(tmp_path):
    path = go_mod(
        tmp_path,
        "module example.com/demo\n"
        "\n"
        "go 1.22\n"
        "\n"
        "require github.com/spf13/cobra v1.8.0\n"
        "require (\n"
        "\tgithub.com/jackc/pgx/v5 v5.7.1\n"
        "\tgolang.org/x/tools v0.26.0 // indirect\n"
        ")\n",
    )
    found = read(path)
    assert found.entries == {"go": ["github.com/spf13/cobra", "github.com/jackc/pgx/v5"]}
    assert found.skipped == []
    assert found.warnings == [f"{path} leaves out 1 indirect Go module requirement"]


def test_go_mod_require_without_space_and_quoted_paths(tmp_path):
    path = go_mod(
        tmp_path,
        "module example.com/demo\n"
        "require(\n"
        "\tgithub.com/a/b v1.0.0\n"
        ")\n"
        "require `github.com/c/d` v1.0.0\n"
        'require "github.com/e/f" v1.0.0\n',
    )
    found = read(path)
    assert found.entries == {"go": ["github.com/a/b", "github.com/c/d", "github.com/e/f"]}


def test_go_mod_indirect_requirements_are_left_out(tmp_path):
    path = go_mod(
        tmp_path,
        "module example.com/demo\n"
        "require github.com/direct/one v1.0.0\n"
        "require (\n"
        "\tgithub.com/indirect/one v1.0.0 // indirect\n"
        "\tgithub.com/indirect/two v1.0.0 // indirect\n"
        ")\n",
    )
    found = read(path)
    assert found.entries == {"go": ["github.com/direct/one"]}
    assert found.warnings == [f"{path} leaves out 2 indirect Go module requirements"]


def test_go_mod_indirect_comment_follows_go_modfile_rule(tmp_path):
    path = go_mod(
        tmp_path,
        "module example.com/demo\n"
        "require (\n"
        "\tgithub.com/direct/note v1.0.0 // not indirect\n"
        "\tgithub.com/indirect/semi v1.0.0 // indirect; kept for tests\n"
        "\tgithub.com/direct/trailing v1.0.0 // indirect;\n"
        ")\n",
    )
    found = read(path)
    assert found.entries == {"go": ["github.com/direct/note", "github.com/direct/trailing"]}
    assert found.warnings == [f"{path} leaves out 1 indirect Go module requirement"]


@pytest.mark.skipif(not os.path.isdir("/dev/fd"), reason="needs /dev/fd")
def test_go_mod_is_read_once_from_a_pipe():
    read_end, write_end = os.pipe()
    os.write(write_end, b"require github.com/a/b v1.0.0\nrequire github.com/c/d v1.0.0\n")
    os.close(write_end)
    try:
        found = read(Path(f"/dev/fd/{read_end}"), "go.mod")
    finally:
        os.close(read_end)
    assert found.entries == {"go": ["github.com/a/b", "github.com/c/d"]}


def test_go_mod_replace_to_local_path_is_skipped(tmp_path):
    path = go_mod(
        tmp_path,
        "module example.com/demo\n"
        "\n"
        "go 1.22\n"
        "\n"
        "require (\n"
        "\tgithub.com/spf13/cobra v1.8.0\n"
        "\texample.com/local v0.0.0\n"
        ")\n"
        "\n"
        "replace example.com/local => ../local\n"
        "replace github.com/spf13/cobra => github.com/myfork/cobra v1.8.1\n",
    )
    found = read(path)
    assert found.entries == {"go": ["github.com/spf13/cobra"]}
    assert found.skipped == [("example.com/local", "replaced by a local path in go.mod")]
    assert found.warnings == [
        f"{path} replaces github.com/spf13/cobra with github.com/myfork/cobra; "
        "github.com/spf13/cobra is watched, not github.com/myfork/cobra"
    ]


def test_go_mod_replace_recognizes_windows_and_dot_directory_paths(tmp_path):
    path = go_mod(
        tmp_path,
        "module example.com/demo\n"
        "require (\n"
        "\tgithub.com/a/b v1.0.0\n"
        "\tgithub.com/a/c v1.0.0\n"
        "\tgithub.com/a/d v1.0.0\n"
        "\tgithub.com/a/e v1.0.0\n"
        "\tgithub.com/a/f v1.0.0\n"
        "\tgithub.com/a/g v1.0.0\n"
        ")\n"
        "replace (\n"
        "\tgithub.com/a/b => ..\\b\n"
        "\tgithub.com/a/c => .\\c\n"
        "\tgithub.com/a/d => .\n"
        "\tgithub.com/a/e => ..\n"
        "\tgithub.com/a/f => \\abs\\f\n"
        "\tgithub.com/a/g => C:rel\n"
        ")\n",
    )
    found = read(path)
    assert found.entries == {}
    assert found.warnings == []
    assert found.skipped == [
        ("github.com/a/b", "replaced by a local path in go.mod"),
        ("github.com/a/c", "replaced by a local path in go.mod"),
        ("github.com/a/d", "replaced by a local path in go.mod"),
        ("github.com/a/e", "replaced by a local path in go.mod"),
        ("github.com/a/f", "replaced by a local path in go.mod"),
        ("github.com/a/g", "replaced by a local path in go.mod"),
    ]


def test_go_mod_replace_block_and_versioned_replace(tmp_path):
    path = go_mod(
        tmp_path,
        "module example.com/demo\n"
        "go 1.22\n"
        "require (\n"
        "\texample.com/one v1.0.0\n"
        "\texample.com/two v1.0.0\n"
        ")\n"
        "replace (\n"
        "\texample.com/one v1.0.0 => ./one\n"
        "\texample.com/two => example.com/other v1.2.3\n"
        ")\n",
    )
    found = read(path)
    assert found.entries == {"go": ["example.com/two"]}
    assert found.skipped == [("example.com/one", "replaced by a local path in go.mod")]
    assert found.warnings == [
        f"{path} replaces example.com/two with example.com/other; "
        "example.com/two is watched, not example.com/other"
    ]


def test_go_mod_replace_to_the_same_module_is_not_warned_about(tmp_path):
    path = go_mod(
        tmp_path,
        "module example.com/demo\n"
        "go 1.22\n"
        "require (\n"
        "\texample.com/one v1.0.0\n"
        "\texample.com/two v1.0.0\n"
        ")\n"
        "replace example.com/one v1.0.0 => example.com/one v1.0.1\n"
        "replace example.com/unused => example.com/fork v1.0.0\n",
    )
    found = read(path)
    assert found.entries == {"go": ["example.com/one", "example.com/two"]}
    assert found.warnings == []


def test_a_warning_is_shown_with_what_was_added(config, tmp_path, capsys):
    path = requirements(tmp_path, "--extra-index-url https://download.pytorch.org/whl/cu121\ntorch\n")
    assert main(["import", "-c", str(config), str(path)]) == 0
    out = capsys.readouterr().out
    assert "Warning:" in out and "https://download.pytorch.org/whl/cu121" in out
    assert "Added torch under pypi" in out


def test_import_test_shows_the_change_and_writes_nothing(config, project, capsys):
    assert main(["import", "--test", "-c", str(config), *files(project)]) == 0
    out = capsys.readouterr().out
    assert "+    - react" in out and "+    - jq" in out
    assert "nothing was written" in out
    assert config.read_text(encoding="utf-8") == EXAMPLE_CONFIG


def test_import_into_a_config_with_no_sources_yet(tmp_path, project):
    config = tmp_path / "youpdated.yaml"
    config.write_text("about:\n  version: 1\nsettings:\n  editor: vim\n", encoding="utf-8")
    assert main(["import", "-c", str(config), str(project / "requirements.txt")]) == 0
    assert config.read_text(encoding="utf-8") == (
        "about:\n  version: 1\nsettings:\n  editor: vim\n\nsources:\n  pypi:\n    - httpx\n    - rich\n"
    )


def test_a_file_that_cannot_be_read_writes_nothing(config, project, capsys):
    assert main(["import", "-c", str(config), str(project / "package.json"), str(project / "nope.txt")]) == 1
    assert "Config error" in capsys.readouterr().out
    assert config.read_text(encoding="utf-8") == EXAMPLE_CONFIG


def test_import_adds_a_feed_readers_subscriptions(config, tmp_path, capsys):
    assert main(["import", "-c", str(config), str(opml(tmp_path))]) == 0
    sources = load_config(config).sources
    assert "https://blog.rust-lang.org/feed.xml" in sources["feed"]
    assert "UCLA_DiR1FfKNvjuUpBHmylQ" in sources["youtube"]
    out = capsys.readouterr().out
    assert "Already watching 440 under steam" in out
    assert sources["steam"][0] == 440 and len(sources["steam"]) == 2


def test_import_without_a_file_is_a_usage_error(config, capsys):
    with pytest.raises(SystemExit):
        main(["import", "-c", str(config)])


# winget export

WINGET_EXPORT = Path(__file__).parent / "fixtures" / "winget-export.json"
WINGET_PACKAGES = ["Audacity.Audacity", "BlenderFoundation.Blender", "Git.Git"]


def winget_export(tmp_path, name="packages.json", text: str | None = None) -> Path:
    path = tmp_path / name
    path.write_text(text if text is not None else WINGET_EXPORT.read_text(encoding="utf-8"), encoding="utf-8")
    return path


def winget_document(**extra) -> str:
    doc = {"$schema": "https://aka.ms/winget-packages.schema.2.0.json", "Sources": [], **extra}
    return json.dumps(doc)


def test_winget_export_adds_winget_packages_and_skips_other_sources(tmp_path):
    found = read(winget_export(tmp_path))
    assert found.entries == {"winget": WINGET_PACKAGES}
    assert found.skipped == [("XP9KHM4BK9FZ7Q", "from winget source `msstore`, not winget")]


@pytest.mark.parametrize("name", ["my-export.json", "packages.txt"])
def test_winget_export_is_detected_by_schema_whatever_the_name(tmp_path, name):
    path = winget_export(tmp_path, name=name)
    assert file_kind(path) == "winget"
    assert read(path).entries == {"winget": WINGET_PACKAGES}


def test_winget_export_can_be_read_with_format_without_the_schema(tmp_path):
    doc = json.loads(WINGET_EXPORT.read_text(encoding="utf-8"))
    del doc["$schema"]
    path = winget_export(tmp_path, name="packages.txt", text=json.dumps(doc))
    with pytest.raises(ConfigError, match="can't tell what kind of file"):
        file_kind(path)
    assert read(path, "winget").entries == {"winget": WINGET_PACKAGES}


def test_winget_export_can_be_read_with_format_whatever_the_name(tmp_path):
    path = winget_export(tmp_path, name="packages.bak")
    assert file_kind(path, "requirements.txt") == "requirements.txt"
    assert read(path, "winget").entries == {"winget": WINGET_PACKAGES}


def test_winget_packages_without_versions_are_read(tmp_path):
    path = winget_export(
        tmp_path,
        text=winget_document(Sources=[{
            "SourceDetails": {"Name": "winget"},
            "Packages": [{"PackageIdentifier": "Git.Git"}],
        }]),
    )
    assert read(path).entries == {"winget": ["Git.Git"]}


def test_winget_export_skips_invalid_packages_and_malformed_sources(tmp_path):
    path = winget_export(
        tmp_path,
        text=winget_document(Sources=[
            "not an object",
            {"SourceDetails": {"Name": "winget"}, "Packages": "not a list"},
            {"SourceDetails": {}, "Packages": [{"PackageIdentifier": "Other.Source"}]},
            {"SourceDetails": {"Name": "winget"}, "Packages": [
                "not an object",
                {"PackageIdentifier": 5},
                {"PackageIdentifier": " "},
                {"PackageIdentifier": " Git.Git "},
                {"PackageIdentifier": "not a winget id"},
            ]},
        ]),
    )
    found = read(path)
    assert found.entries == {"winget": ["Git.Git"]}
    assert found.skipped == [
        ("Other.Source", "from a source other than winget"),
        ("not a winget id", "`not a winget id` is not a winget package id, expected `Publisher.Package` as `winget show` names it"),
    ]
    assert found.warnings == [
        f"{path} has a source entry that is not an object",
        f"{path} has a source without a Packages list",
    ]


@pytest.mark.parametrize(
    "text, message",
    [
        ("[]", "its top level is not an object"),
        ("{}", "expected a Sources list"),
        (winget_document(Sources={}), "expected a Sources list"),
    ],
)
def test_winget_export_with_a_wrong_shape_is_an_error(tmp_path, text, message):
    path = winget_export(tmp_path, name="packages.json", text=text)
    with pytest.raises(ConfigError, match=message):
        read(path, "winget")


def test_winget_export_that_is_not_json_is_an_error(tmp_path):
    path = winget_export(tmp_path, name="packages.json", text="{ nope")
    with pytest.raises(ConfigError, match="is not valid JSON"):
        read(path, "winget")


def test_import_adds_winget_packages_and_skips_other_sources(config, tmp_path, capsys):
    assert main(["import", "-c", str(config), str(winget_export(tmp_path))]) == 0
    sources = load_config(config).sources
    assert set(sources["winget"]) == set(WINGET_PACKAGES)
    assert "XP9KHM4BK9FZ7Q" not in sources["winget"]
    assert "XP9KHM4BK9FZ7Q" in capsys.readouterr().out


@pytest.mark.skipif(not crypto.available(), reason="cryptography is not installed")
def test_an_encrypted_config_stays_encrypted(config, project, monkeypatch):
    monkeypatch.setenv(crypto.PASSPHRASE_ENV, PASSPHRASE)
    config.write_bytes(crypto.encrypt(EXAMPLE_CONFIG.encode("utf-8"), PASSPHRASE))

    assert main(["import", "-c", str(config), str(project / "Brewfile")]) == 0
    assert crypto.is_encrypted_file(config)
    assert b"homebrew" not in config.read_bytes()
    assert "jq" in load_config(config, passphrase=PASSPHRASE).sources["homebrew"]
