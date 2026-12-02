# pstack for Antigravity (`pstack-agy-plugin`)

Official [Google Antigravity](https://antigravity.google/docs/plugins) plugin packaging of [Lauren Tan's `pstack`](https://github.com/cursor/plugins/tree/main/pstack) — rigorous engineering playbooks, 59 skills, 24 engineering principles, and specialized subagents.

> _"If you want to go fast, go deep first. pstack helps you write less, but higher quality code."_

## Install globally (across all projects)

### From GitHub via `agy` CLI

```bash
agy plugin install https://github.com/sudevschiz/pstack-agy-plugin
```

### From a local clone

```bash
git clone https://github.com/sudevschiz/pstack-agy-plugin.git
agy plugin validate --strict ./pstack-agy-plugin
agy plugin install ./pstack-agy-plugin
agy plugin list
```

Antigravity installs global plugins to `~/.gemini/config/plugins/pstack-agy-plugin/`, making all 59 skills, 2 agents, and the harness adapter rule available across every workspace.

## What's included

- **59 skills** (`skills/`):
  - Entry points: `/poteto-mode`, `/poteto-help`, `/in-your-own-words`, `/sharpen`, `/reframe`
  - Investigation & review: `/how`, `/why`, `/teach`, `/recall`, `/blast-radius`, `/interrogate`
  - Architecture & execution: `/architect`, `/arena`, `/swarm`, `/tdd`, `/unslop`, `/no-comments`, `/statechart`, `/benchmark-checklist`
  - Verification & learning: `/create-verification-skill`, `/maintain-verification-skill`, `/create-formal-verification-skill`, `/maintain-formal-verification-skill`, `/correct`, `/reflect`, `/show-me-your-work`
  - **24 engineering principles** (`principle-*` skills)
- **2 custom agents** (`agents/`):
  - `poteto-agent` — delegate subagent for `/poteto-mode` playbooks (`subagent: true`, `model: inherit`)
  - `comment-sicko` — comment-deletion and workaround-auditing agent (`subagent: true`, `mainAgent: true`)
- **1 Antigravity harness adapter rule** (`rules/antigravity-adapter.md`):
  - Loaded on demand (`trigger: model_decision`) whenever pstack skills or agents are invoked, mapping Cursor tool names (`Task`, `AskQuestion`, todolist), model tiers, and config paths to Antigravity equivalents (`invoke_subagent`, `ask_question`, `update_steps`, `~/.gemini/config/`).

## Syncing with upstream `cursor/plugins/pstack`

Run the included sync script to check `cursor/plugins` for upstream updates to `pstack/`, convert them into the official Antigravity plugin format, validate with `agy plugin validate --strict`, and reinstall locally:

```bash
./scripts/sync_upstream.py --check
./scripts/sync_upstream.py --sync
```

See [docs/guide/README.md](./docs/guide/README.md) for the full pstack user guide and [docs/UPSTREAM_README.md](./docs/UPSTREAM_README.md) for the original upstream README.

## License

MIT — original `pstack` by Lauren Tan (`cursor/plugins`), adapted for Antigravity.
