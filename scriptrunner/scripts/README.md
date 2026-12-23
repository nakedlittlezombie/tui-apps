# scripts/

Save each `.sh` (Bash) or `.py` (Python) script in its own subfolder here
(e.g. `my_script/my_script.sh`) and it will automatically appear in
**ScriptRunner**.

## Metadata header

Add optional `# @key: value` comments near the top of your script:

```bash
#!/usr/bin/env bash
# @name: My Script
# @description: Short one-line description shown in the TUI
# @requires: jq, curl
```

```python
#!/usr/bin/env python3
# @name: My Python Script
# @description: Short one-line description shown in the TUI
# @requires: pip:requests, ffmpeg
```

## Requirement prefixes

- `command` (e.g. `jq`, `curl`) — checked on `PATH` with `shutil.which`.
- `pip:package` (e.g. `pip:requests`) — checked via `importlib.metadata` and
  installed with `uv pip install` (or `python3 -m pip install`) if missing.
