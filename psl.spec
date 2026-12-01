# PyInstaller spec for the PSL Draft & Auction System (GUI).   Build with:  pyinstaller psl.spec
# Bundled (read-only, unpacked to a temp folder at run time): psl.db (the starting database), schema.sql, data/
# Created next to the .exe on first run (permanent): psl.db, gui_settings.json, exports/
import os
here = os.path.abspath(os.path.dirname(SPEC))

a = Analysis(
    [os.path.join(here, "gui.py")],
    pathex=[here],
    datas=[(os.path.join(here, "psl.db"), "."),
           (os.path.join(here, "schema.sql"), "."),
           (os.path.join(here, "data"), "data")],
    hiddenimports=["psl_engine", "season", "explain", "security"],
    excludes=["matplotlib", "numpy", "pandas", "PIL"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [],
          name="PSL2027",
          console=False,            # no black console window; set True while debugging a crash
          upx=False)
