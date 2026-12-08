#!/usr/bin/env python3
"""Read or navigate an existing, unselected Chrome tab on macOS."""

import argparse
import json
import subprocess
import sys
import threading
from urllib.parse import urlsplit


APPLESCRIPT = """
function run(args) {
  const [windowId, tabId, url, pattern] = args;
  const chrome = Application('Google Chrome');
  const window = chrome.windows().find(w => String(w.id()) === windowId);
  if (!window) throw Error('The requested Chrome window is gone.');
  const tab = window.tabs().find(t => String(t.id()) === tabId);
  const selected = () => String(window.activeTab().id());
  const original = selected();
  if (!tab || original === tabId) throw Error('The tab must exist and be unselected.');
  if (url) {
    tab.execute({javascript: 'location.assign(' + JSON.stringify(url) + '); true'});
    delay(5);
  }
  const read = '(() => { const p = new RegExp(' + JSON.stringify(pattern) +
    ', "i"); return JSON.stringify({focused: document.hasFocus(), lines: ' +
    '(document.body?.innerText || "").split(String.fromCharCode(10))' +
    '.filter(s => s.trim() && p.test(s)).slice(0, 35)}) })()';
  const result = JSON.parse(tab.execute({javascript: read}));
  if (selected() !== original || result.focused) throw Error('Chrome tab focus changed.');
  return JSON.stringify({url: tab.url(), selectedTab: original, lines: result.lines});
}
"""


def foreground():
    return subprocess.check_output(["/usr/bin/lsappinfo", "front"], text=True).strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("window_id")
    parser.add_argument("tab_id")
    parser.add_argument("--url", default="", help="Optional HTTPS destination")
    parser.add_argument("--match", default=".", help="Regular expression for returned lines")
    args = parser.parse_args()
    if args.url:
        url = urlsplit(args.url)
        if url.scheme != "https" or not url.hostname or url.username or url.password:
            parser.error("--url must be an HTTPS URL without credentials")

    chrome = subprocess.run(
        ["/usr/bin/pgrep", "-fx", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"],
        capture_output=True,
    )
    if chrome.returncode:
        parser.exit(1, "The existing Chrome process is unavailable.\n")

    initial = foreground()
    observed = [initial]
    done = threading.Event()

    def sample_foreground():
        while not done.wait(0.05):
            current = foreground()
            if current != observed[-1]:
                observed.append(current)

    monitor = threading.Thread(target=sample_foreground)
    monitor.start()
    try:
        run = subprocess.run(
            ["/usr/bin/osascript", "-l", "JavaScript", "-e", APPLESCRIPT,
             args.window_id, args.tab_id, args.url, args.match],
            text=True, capture_output=True, timeout=25,
        )
    finally:
        done.set()
        monitor.join()
    final = foreground()
    if final != observed[-1]:
        observed.append(final)
    if len(observed) > 1:
        print(f"Foreground app changed during the operation: {' → '.join(observed)}. "
              "Check whether Chrome was activated before continuing.", file=sys.stderr)
    if run.returncode:
        parser.exit(1, run.stderr)
    print(json.dumps(json.loads(run.stdout), ensure_ascii=False))


if __name__ == "__main__":
    main()
