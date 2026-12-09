# PyInstaller's recipe for the bundled engine for desktop apps
import os

from PyInstaller.utils.hooks import collect_submodules

analysis = Analysis(
    [os.path.join(SPECPATH, "entry.py")],
    pathex=[os.environ["YOUPDATED_ENGINE_SOURCE"]],
    hiddenimports=[
        # build.py writes this; api.py imports it by name
        "youpdated._build",
        # rich picks its Unicode tables by name at runtime
        *collect_submodules("rich._unicode_data"),
    ],
    # never used by the engine. Rich reaches pygments and markdown_it only for tracebacks, syntax and
    # markdown, httpcore uses anyio (and so asyncio) only for async clients, and nothing starts processes
    excludes=[
        "tkinter", "test", "unittest", "pydoc", "pip", "setuptools",
        "pygments", "markdown_it", "mdurl", "anyio", "asyncio", "multiprocessing", "xmlrpc",
        # pure-Python fallbacks of the C modules the bundled Python has
        "_pydecimal", "_pydatetime",
    ],
    noarchive=False,
    # bytecode without docstrings or asserts: nothing reads a docstring, and the asserts only narrow types
    optimize=2,
)
pyz = PYZ(analysis.pure)
exe = EXE(
    pyz,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name="youpdated-engine",
    console=True,
    upx=False,
)
COLLECT(exe, analysis.binaries, analysis.datas, name="youpdated-engine", upx=False)
