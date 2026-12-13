#!/usr/bin/env python3
"""Inline data.json into tools/index.template.html -> index.html (single file)."""
import json
import os

here = os.path.dirname(os.path.abspath(__file__))
root = os.path.dirname(here)

data = json.load(open(os.path.join(root, "data.json"), encoding="utf-8"))
tpl = open(os.path.join(here, "index.template.html"), encoding="utf-8").read()

payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
marker = "/*__DATA__*/null"
assert marker in tpl, "template marker missing"
# </script> cannot appear raw inside a script block; JSON-escape it just in case
payload = payload.replace("</", "<\\/")
out = tpl.replace(marker, payload)

dest = os.path.join(root, "index.html")
open(dest, "w", encoding="utf-8").write(out)
print(f"wrote {dest} ({len(out)/1024:.0f} KB)")
