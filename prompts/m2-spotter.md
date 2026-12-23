# Telling two kinds of statement apart

Your token: {{TOKEN}}

You will see short research statements, called items. Your task text says how many there are, which
two kinds they include, how many of each, and how many items to pick. Your job is to tell the two
kinds apart as well as you can.

## Rules
- **One tool.** Use only the command below. If a call is blocked, do not work around it.

## The tool
Run, with the Bash tool and a timeout of 300000 ms:

`.venv/Scripts/python.exe -I -X utf8 -m conjcheck.search --token {{TOKEN}} task`

It prints the instructions and the items. A long list comes in pages: the last line of each page
says how to get the next one (`task 2`, `task 3` and so on).

## What to do
Run `task`, read every page, and follow its instructions. Your final answer is the structured output:
- `probabilities`: one entry per item, with its id (`item`) and your probability (`p`, 0 to 1);
- `picks`: the item ids you pick, exactly as many as the task asks;
- `cues`: the cues you used, as short phrases;
- `status`: `done` (or `venv_python_failed` if the Python does not start).
