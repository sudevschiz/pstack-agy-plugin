---
trigger: model_decision
description: Antigravity (agy) harness adapter for pstack skills and agents. Load whenever invoking or following any pstack skill (such as /poteto-mode, /setup-pstack, /swarm, /arena, /interrogate, /no-comments, /recall, /reflect, /create-verification-skill) or spawning pstack subagents.
---

# pstack in Antigravity (`agy`)

pstack skills were authored with Cursor tool names, model slugs, and paths. When running pstack in Antigravity, map Cursor concepts using the tables below and never pass a field or model slug that Antigravity's tool schema rejects.

## Tools

| Cursor | Antigravity (`agy`) |
| --- | --- |
| `Task` | `invoke_subagent` (`TypeName`, `Role`, `Prompt`, `Model`, `Workspace`) |
| `AskQuestion` | `ask_question` (for multiple-choice) or plain text (for yes/no) |
| Open a todolist / `TodoWrite` | `update_steps` |
| Run another pstack skill (`/name` or "the **name** skill") | Read `~/.gemini/config/plugins/pstack-agy-plugin/skills/<name>/SKILL.md` and follow it |
| `Grep`, `Glob` | `run_command` with `rg` / `find` (or built-in search tools if available) |

## Subagents and Models

| Cursor | Antigravity (`agy`) |
| --- | --- |
| `subagent_type: "poteto-agent"` | `TypeName: "poteto-agent"` |
| `subagent_type: "comment-sicko"` | `TypeName: "comment-sicko"` |
| `subagent_type: "generalPurpose"` | `TypeName: "self"` (or `"research"` when `readonly: true`) |
| `run_in_background: true` | Omit — `invoke_subagent` always runs in the background and notifies on completion |
| `environment: "cloud"` | `Workspace: "share"` or `"branch"` |
| `environment: "local"` | `Workspace: "inherit"` (default) |
| `resume` | Message the existing subagent with `send_message` using its `conversationId`, or spawn a fresh subagent with prior context |
| Cursor model slugs (`claude-opus-*`, `claude-fable-*`, `gemini-4-neon-*`) | `Model` accepts only `"inherit"`, `"pro"`, `"flash"`, or `"flash_lite"`. Use `"inherit"` (or `"pro"` for heavy reasoning, `"flash"` for lighter tasks). Note the mapping when reporting. |

## Paths

| Cursor | Antigravity (`agy`) |
| --- | --- |
| `~/.cursor/plugins/` | `~/.gemini/config/plugins/` (this plugin installs to `~/.gemini/config/plugins/pstack-agy-plugin/`) |
| `.cursor-plugin/plugin.json` | `plugin.json` |
| `.cursor/skills/`, `~/.cursor/skills/` | `.agents/skills/`, `~/.gemini/config/skills/` |
| `.cursor/rules/*.mdc` | `.agents/rules/*.md` or `AGENTS.md` |
| `~/.cursor/rules/pstack-models.mdc` | `~/.gemini/config/rules/pstack-models.md` |
| `~/.cursor/projects/<slug>/agent-transcripts/` | `~/.gemini/antigravity-cli/brain/<conversation-id>/.system_generated/logs/transcript.jsonl` |

## Cursor-only features

Antigravity does not have Cursor Automations/routines, Bugbot, or Cursor cloud agent dashboards. When a step requires one, note `Skipped in Antigravity: <step> (<reason>)` in one line and continue to the next step. For PR operations, use `gh` CLI commands.
