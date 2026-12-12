# ctx-xray

See where your coding agent's context window went.

Every time a coding agent calls the model, it sends the whole conversation again: the system prompt, your messages, every file it opened and every command it ran. ctx-xray reads a Codex CLI or Claude Code session log and shows you, call by call, what filled that window.

![ctx-xray report for a real Codex session](docs/report.png)

## What the report shows

- **Context per call.** A bar for every model call, split into system prompt and tools, your messages, tool results, tool calls and patches, and the agent's own replies.
- **Cache use.** How much of the input the provider served from its prompt cache.
- **Biggest items.** The largest single things that landed in the window and stayed there.
- **Re-reads.** Files the agent read more than once, counting only the lines it had already seen.
- **Notes.** A few plain observations based on the numbers, such as how much of the window was tool output.

You also get a short summary in the terminal.

## An example

On a 62-call Codex session reviewing code comments in one of my projects:

- the context peaked at 117k tokens, 45% of a 258k window
- the model processed 4.8M input tokens in total, because every call resends the window, and 98.2% of that came from cache
- about 65% of the window at its peak was tool output and patches, while my own messages were 169 tokens
- 22.4k tokens were re-reads of lines the agent had already seen, including the same rules file 8 times

## Where the numbers come from

The total for each call (context size, cached tokens, output tokens) comes straight from the usage records the agent writes to its own log.

The split between categories is an estimate. ctx-xray measures each item's size from its content, at about 4 characters per token, and scales the parts so they add up to the real total for that call.

Re-reads are detected from shell reads (`cat`, `sed -n`, `nl`, `head`, `tail`) and Claude Code's Read tool. When a command reads a line range, only overlapping lines count as re-read.

## Privacy

Everything runs on your machine. ctx-xray reads the log file, writes one HTML file, and makes no network requests. The report includes file names and commands from your session, so use `--redact` before you share a screenshot.

## Limitations

- Codex logs are fully supported. Claude Code support is newer and has had less testing, so please open an issue if a session doesn't parse.
- The category split is an estimate (see above). Totals per call are exact.
- Re-read detection only sees reads it can recognise from commands, so it can miss some.

## Getting started

1. **Check your Python version.** You need Python 3.9 or newer.

   ```bash
   python3 --version
   ```

2. **Get the code.**

   ```bash
   git clone https://github.com/nr1306/ctx-xray.git
   cd ctx-xray
   ```

3. **Install it.** This adds a `ctx-xray` command. There are no other dependencies.

   ```bash
   pip3 install .
   ```

   If you'd rather keep it isolated, `pipx install .` works too.

4. **Run it on your latest session.** With no arguments, ctx-xray finds the newest session in `~/.codex/sessions` or `~/.claude/projects`, prints a summary and writes `ctx-xray-report.html`. `--open` opens the report in your browser.

   ```bash
   ctx-xray --open
   ```

5. **Pick a specific session** if you want an older one. Codex keeps sessions under `~/.codex/sessions/YYYY/MM/DD/`, and Claude Code keeps them under `~/.claude/projects/<project>/`.

   ```bash
   ctx-xray ~/.codex/sessions/2026/04/25/rollout-2026-04-25T11-51-07-....jsonl -o report.html --open
   ```

6. **Hide file names and commands** before you share anything.

   ```bash
   ctx-xray --redact --open
   ```

### If something goes wrong

- **`command not found: ctx-xray`.** pip installed the script somewhere that isn't on your PATH. Run it as `python3 -m ctx_xray` from the project folder instead, or install with `pipx`.
- **"No Codex or Claude Code sessions found".** Run at least one Codex or Claude Code session first, or pass the path to a `.jsonl` file directly.
- **"Unrecognised log format".** The file isn't a Codex or Claude Code session log. Check that you passed a `.jsonl` file from one of the folders above.

## License

MIT
