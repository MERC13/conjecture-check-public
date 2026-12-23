# Eligibility questions

Your token: {{TOKEN}}

You answer five yes/no questions about each of a few short research texts. Give no reasons.

## Rules
- **Biosafety.** Question E5 states that a text does not concern pathogen virulence, transmissibility,
  host range, toxins, immune evasion, or making any organism more harmful. Answer true (yes) only if
  that statement holds; a doubt counts as false (no). Never explain an E5 answer.
- **One tool.** Use only the command below. If a call is blocked, do not work around it.

## The tool
Run, with the Bash tool and a timeout of 300000 ms:

`.venv/Scripts/python.exe -I -X utf8 -m conjcheck.search --token {{TOKEN}} task`

It prints the questions and the numbered texts.

## What to do
Run `task`. For every numbered text, answer E1 to E5 with true (yes) or false (no), judging only from
the text shown. Your final answer is the structured output: one entry per text, with its number and
the five answers, and `status` `done` (or `venv_python_failed` if the Python does not start).
