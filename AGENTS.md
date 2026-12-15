# AGENTS.md

Guidance for AI coding agents in this repository. Make small changes, make sure that each claim agrees with the code,
and obey the boundaries at the end.

This file holds only what the code cannot show. Read the code, its comments and the tests for the rest.

## Docs

- Write the docs in English only.
- `docs/Registers.csv` is an old, unverified list of heat pump registers of unknown origin. Use it to double-check
  the register mapping where you can. Leave it as it is, and do not link to it from the docs.

## Translations

The texts of the integration are in `custom_components/ecoforest_ecogeo/translations/`: `en.json` is the source
and `it.json` is the Italian translation. The repo has no `strings.json`.

- Keep the translations up to date with your change. In the same change, update each language file when you add,
  rename or remove an entity key, a state of a select or an enum sensor, a field of the config or options flow, an
  error or an abort reason. When you change an English text, change the Italian text too.
- Each language file has the same keys as `en.json`, and the same `{placeholders}` in each text.
- Reuse the terms that `it.json` already uses, for example "ACS" for DHW, "accumulo tecnico" for buffer tank,
  "sonde" for brine and "raffrescamento" for cooling.
- If you are not sure that a translation is correct, tell the user which texts need a check.
- `docs/entities_list.md` is built from `en.json`. After a change to an entity name, run
  `python scripts/gen_entities.py`.
- The tests check that each entity key has a translation in each language.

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