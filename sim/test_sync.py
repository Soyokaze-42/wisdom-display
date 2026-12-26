"""Check the sheet download and the choice between tabs.

Runs the real sync_data() against a fake network and a temporary directory.

    ./.venv/bin/python test_sync.py
"""

import csv
import io
import os
import pathlib
import sys
import tempfile
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from preview import install_stubs, load_code, _VPath

install_stubs()
os.environ["SHEET_ID"] = "1AbCdEfGhIjKlMnOpQrStUvWxYz_0123456789-abcde"
os.environ["CIRCUITPY_WIFI_SSID"] = "testnet"
failures = []

WISDOM = '"Passage","Text","Version",""\n"P 1:1","a ""b"", c","WEB",""\n"P 1:2","d","WEB",""'
PSALMS = '"Passage","Text","Version"\n"Ps 1:1","e","WEB"'
SECRET = '"Message","Signature"\n"HI","me"\n"YO","me"'
TABS = {"Wisdom Passages": WISDOM, "Secret Messages": SECRET, "Psalms & Songs": PSALMS}


def check(name, got, want):
    """Record a failure unless got equals want."""
    if got != want:
        failures.append(f"{name}: got {got!r}, want {want!r}")


def load(sheets):
    """Re-import wisdom.py with the given SHEETS."""
    os.environ["SHEETS"] = sheets
    return load_code()


def sync(root, sheets, **broken):
    """Run one sync against a fake network.

    Args:
        root: Host directory standing in for the board's filesystem.
        sheets: SHEETS to run with.
        broken: status and body to answer with for the tab named by tab.

    Returns:
        A dict of the tabs fetched, whether the sync was stamped, the rows
        cached by directory, and the module.
    """
    _VPath.roots = {"": root} # everything, "/" included
    mod = load(sheets)
    fetched = []

    class Response:
        def __init__(self, status, text):
            self.status_code, self.text = status, text

        def close(self):
            pass

    class Session:
        def __init__(self, *args):
            pass

        def get(self, url):
            name = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["sheet"][0]
            fetched.append(name)
            if name == broken.get("tab"):
                return Response(broken.get("status", 200), broken.get("body", ""))
            # Like the real one: an unknown name gets the first tab.
            return Response(200, TABS.get(name, WISDOM))

    class Radio:
        def connect(self, *args):
            pass

        def stop_station(self):
            pass

    mod.adafruit_requests.Session = Session
    mod.wifi.radio = Radio()
    mod.microcontroller.nvm[:8] = bytes(8)
    mod.WisdomData.sync_data()
    return {"fetched": fetched, "stamped": any(mod.microcontroller.nvm[:8]),
            "rows": {s.directory: s.row_count() for s in mod.SOURCES}, "mod": mod}


def fresh():
    """An empty stand-in for the board's filesystem."""
    return pathlib.Path(tempfile.mkdtemp(dir=scratch.name))


scratch = tempfile.TemporaryDirectory()

# --- downloading -------------------------------------------------------------
root = fresh()
(root / "lib").mkdir()
got = sync(root, "Wisdom Passages:99, Secret Messages:1")
check("both tabs", got["fetched"], ["Wisdom Passages", "Secret Messages"])
check("stamped", got["stamped"], True)
check("original directories kept", got["rows"], {"data": 2, "secret_messages": 2})
check("row cached as tsv", (root / "data/1.tsv").read_text(), 'P 1:1\ta "b", c\tWEB')

got = sync(root, "Wisdom Passages:5, Psalms & Songs:5, Secret Messages:0")
check("weight 0 not fetched", got["fetched"], ["Wisdom Passages", "Psalms & Songs"])
check("three sources, rows kept while off", sorted(got["rows"].values()), [1, 2, 2])
check("stamped with one off", got["stamped"], True)
extra = got["mod"].SOURCES[1].directory

got = sync(root, "Wisdom Passages:1, Psalms & Songs", tab="Psalms & Songs", status=500)
check("a failed tab blocks the stamp", got["stamped"], False)
check("and keeps its rows", got["rows"][extra], 1)
check("and unlisted rows wait for a good sync", (root / "secret_messages").exists(), True)

got = sync(root, "Wisdom Passages:1")
check("unlisted tabs removed", sorted(p.name for p in root.iterdir()),
      ["counts.tsv", "data", "lib"])

# --- wrong tabs --------------------------------------------------------------
got = sync(fresh(), "Wisdom Passages:9, Secrt Mesages:1")
check("a misspelled tab is caught", got["stamped"], False)
check("and not cached", sorted(got["rows"].values()), [0, 2])
for body in ("<!DOCTYPE html>\n<html>", "", '"Passage","Text","Version"', '"Foo"\n"bar"'):
    root = fresh()
    sync(root, "Wisdom Passages:1")
    got = sync(root, "Wisdom Passages:1", tab="Wisdom Passages", body=body)
    check(f"unusable body {body!r}", (got["stamped"], got["rows"]), (False, {"data": 2}))

# --- dates -------------------------------------------------------------------
root = fresh()
TABS["Days"] = '"Title","Text","DATE"\n"a","b","12-25"\n"c","d",""\n"e","f","soon"\n"g","h","2027-03-14"'
got = sync(root, "Days:1")
check("dates noted", got["mod"].read_dates(),
      {got["mod"].SOURCES[0].directory: {1: (0, 12, 25), 4: (2027, 3, 14)}})
got = sync(root, "Wisdom Passages:1")
check("dates go with their tab", got["mod"].read_dates(), {})
got = sync(fresh(), "Wisdom Passages:1, Days:1", tab="Days", status=500)
check("the bad tab is named", got["mod"].trouble_text(), 'No rows in "Days"')

# --- counts.tsv as older firmware wrote it -----------------------------------
root = fresh()
got = sync(root, "Wisdom Passages:1")
(root / "counts.tsv").write_text("899\t1")
check("old counts file ignored", got["mod"].SOURCES[0].row_count(), 2)

# --- weights -----------------------------------------------------------------
mod = load("A:3, B:1, C:0")
picks = [mod.weighted_choice([s for s in mod.SOURCES if s.weight]).name for _ in range(20000)]
check("weights respected", abs(picks.count("A") / 20000 - 0.75) < 0.02, True)
check("weight 0 never drawn", "C" in picks, False)
check("bad SHEETS falls back", [s.name for s in load("A:0").SOURCES],
      ["Wisdom Passages", "Secret Messages"])

# --- parsing and URLs --------------------------------------------------------
check("utf-8 encoded", mod.quote_url("é& a"), "%C3%A9%26%20a")
for text in ('"a","b"\n"c","d"', '"a","b"\r\n"c","d"\r\n', 'a,b\nc,', '"x"",""y","z"\n"","w"',
             '"a, b",""""\n', '"a",\n"b",'):
    check(f"csv {text!r}", list(mod.csv_rows(text)),
          list(csv.reader(io.StringIO(text, newline=""))))
check("line break in a cell", list(mod.csv_rows('"a\nb\tc","d"')), [["a b c", "d"]])
check("truncated cell ends", list(mod.csv_rows('"a","b')), [["a", "b"]])

scratch.cleanup()
print("FAILURES:\n  " + "\n  ".join(failures) if failures else "all checks passed")
sys.exit(1 if failures else 0)
