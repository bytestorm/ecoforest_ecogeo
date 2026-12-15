# AGENTS.md

Guidance for AI coding agents in this repository. Make small changes, make sure that each claim agrees with the code,
and obey the boundaries at the end.

This file holds only what the code cannot show. Read the code, its comments and the tests for the rest.

## Docs

- Write the docs in English only.
- `docs/Registers.csv` is an old, unverified list of heat pump registers of unknown origin. Use it to double-check
  the register mapping where you can. Leave it as it is, and do not link to it from the docs.

## Tests

The repo has no requirements file for the tests. Install the packages by hand:

```sh
pip install pytest pyecoforest
python -m pytest tests
```

## Agent boundaries

- Never run a git command that changes the repository (for example `add`, `commit`, `push`, `switch`, `checkout`,
  `mv`, `rm`, `merge`, `rebase`, `reset`, `stash`, `restore`) unless the user asks for it.
- Do not change a production Home Assistant unless the user asks for it.
- Do not write to a real heat pump or Easynet gateway (entity writes or direct set requests) unless the user asks for it.