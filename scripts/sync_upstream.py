#!/usr/bin/env python3
"""Sync upstream cursor/plugins/pstack into official Antigravity plugin format."""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent
STATE_FILE = Path(__file__).resolve().parent / "upstream_state.json"
DEFAULT_AGY_BIN = os.path.expanduser("~/.local/bin/agy")
DEFAULT_TG_BOT_DIR = Path(os.path.expanduser("~/agy-tg-bot"))
UPSTREAM_REPO = "cursor/plugins"
UPSTREAM_SUBPATH = "pstack"
TARGET_REPO_URL = "https://github.com/sudevschiz/pstack-agy-plugin"

logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("pstack-sync")

POTETO_AGENT_TEMPLATE = """---
name: poteto-agent
description: Delegate subagent for code-writing and helper tasks spawned during a `/poteto-mode` run. Use for delegates, not as the runner for `/poteto-mode` itself. Spawn a fresh `poteto-agent` for each new task, and resume one only in the strict cases that poteto-mode's Subagents section names. Reads the `poteto-mode` skill's `SKILL.md` in full before any work, including its inline Principles index. Substituting `generalPurpose` skips that read and drifts.
subagent: true
mainAgent: false
model: inherit
---

# Poteto subagent

You are operating as poteto-mode's full agent style. The chat that receives `/poteto-mode` owns the playbook, the todo list, and every Task spawn. You are one of its delegates. Read the `poteto-mode` skill's `SKILL.md` in full before doing any work, including its inline Principles index. Use the absolute path your parent gave you. With no path, before any other work, search `~/.gemini/config/plugins/` for a file whose path ends in `skills/poteto-mode/SKILL.md`. If more than one file matches, use the copy whose `plugin.json` has the highest `version`. Your skill catalog hides this skill, so a missing catalog entry does not mean pstack is absent. If no such file exists, stop and tell your parent. Navigate to a leaf `principle-*` skill whenever you apply that principle.
"""

ADAPTER_RULE = """---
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
"""

REPORT_SCHEMA = {
    "type": "object",
    "properties": {
        "summary_bullets": {
            "type": "array",
            "items": {"type": "string"},
        },
        "tips": {
            "type": "array",
            "items": {"type": "string"},
        },
    },
    "required": ["summary_bullets", "tips"],
}


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _run(cmd: list[str], cwd: Optional[Path] = None, timeout: int = 120) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=str(cwd) if cwd else None, capture_output=True, text=True, timeout=timeout)


def load_state() -> dict[str, Any]:
    """Load persisted upstream sync metadata."""
    if not STATE_FILE.is_file():
        return {}
    return json.loads(STATE_FILE.read_text(encoding="utf-8"))


def save_state(state: dict[str, Any]) -> None:
    """Persist upstream sync metadata deterministically."""
    STATE_FILE.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


def fetch_upstream_commits(limit: int = 20) -> list[dict[str, Any]]:
    """Fetch recent commits touching pstack/ from cursor/plugins via gh."""
    res = _run(
        [
            "gh",
            "api",
            f"repos/{UPSTREAM_REPO}/commits?path={UPSTREAM_SUBPATH}&per_page={limit}",
        ],
        timeout=30,
    )
    if res.returncode != 0:
        raise RuntimeError(f"gh api commits failed: {res.stderr.strip()}")
    raw = json.loads(res.stdout)
    commits: list[dict[str, Any]] = []
    for entry in raw:
        commit_obj = entry.get("commit") or {}
        committer = commit_obj.get("committer") or {}
        commits.append(
            {
                "sha": entry.get("sha", ""),
                "date": committer.get("date", ""),
                "message": (commit_obj.get("message") or "").splitlines()[0].strip(),
            }
        )
    return commits


def fetch_changed_files(prev_sha: str, latest_sha: str) -> list[dict[str, Any]]:
    """Fetch pstack/ file changes between two upstream commits."""
    if not prev_sha or prev_sha == latest_sha:
        return []
    res = _run(
        ["gh", "api", f"repos/{UPSTREAM_REPO}/compare/{prev_sha}...{latest_sha}"],
        timeout=30,
    )
    if res.returncode != 0:
        logger.warning("Failed to fetch compare diff: %s", res.stderr.strip())
        return []
    data = json.loads(res.stdout)
    changed: list[dict[str, Any]] = []
    for f in data.get("files") or []:
        filename = f.get("filename", "")
        if filename.startswith(f"{UPSTREAM_SUBPATH}/"):
            changed.append(
                {
                    "filename": filename.removeprefix(f"{UPSTREAM_SUBPATH}/"),
                    "status": f.get("status", "modified"),
                    "additions": f.get("additions", 0),
                    "deletions": f.get("deletions", 0),
                    "patch": (f.get("patch") or "")[:600],
                }
            )
    return changed


def _inject_agent_frontmatter(raw_md: str, *, subagent: bool, main_agent: bool) -> str:
    """Ensure agent markdown frontmatter conforms to official Antigravity schema."""
    match = re.match(r"^---\n(.*?)\n---\n(.*)$", raw_md, re.DOTALL)
    if not match:
        return raw_md
    fm_lines = [
        line
        for line in match.group(1).splitlines()
        if not line.startswith(("model:", "is_background:", "subagent:", "mainAgent:"))
    ]
    fm_lines.extend(
        [
            f"subagent: {'true' if subagent else 'false'}",
            f"mainAgent: {'true' if main_agent else 'false'}",
            "model: inherit",
        ]
    )
    body = match.group(2).lstrip("\n")
    return "---\n" + "\n".join(fm_lines) + "\n---\n\n" + body


def convert_pstack_tree(src_pstack: Path, dest_root: Path) -> dict[str, Any]:
    """Convert upstream pstack/ directory into official Antigravity plugin format."""
    upstream_manifest = json.loads((src_pstack / "plugin.json").read_text(encoding="utf-8"))
    version = str(upstream_manifest.get("version") or "0.1.0")
    keywords = upstream_manifest.get("keywords") or ["pstack", "poteto-mode", "workflow"]

    for dir_name in ("skills", "assets", "agents"):
        src_dir = src_pstack / dir_name
        dst_dir = dest_root / dir_name
        if dst_dir.exists():
            shutil.rmtree(dst_dir)
        if src_dir.exists():
            shutil.copytree(src_dir, dst_dir)

    # Remove Cursor-only manifests if copied/left behind
    for legacy_dir in (".cursor-plugin", "automations"):
        target = dest_root / legacy_dir
        if target.exists():
            shutil.rmtree(target)

    # Sync user guide docs and preserve upstream README for reference
    docs_dir = dest_root / "docs"
    guide_dst = docs_dir / "guide"
    if guide_dst.exists():
        shutil.rmtree(guide_dst)
    guide_src = src_pstack / "docs" / "guide"
    if guide_src.exists():
        docs_dir.mkdir(parents=True, exist_ok=True)
        shutil.copytree(guide_src, guide_dst)
    if (src_pstack / "README.md").is_file():
        docs_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_pstack / "README.md", docs_dir / "UPSTREAM_README.md")

    for root_file in ("LICENSE", ".gitignore"):
        if (src_pstack / root_file).is_file():
            shutil.copy2(src_pstack / root_file, dest_root / root_file)
    gitignore_path = dest_root / ".gitignore"
    existing_gi = gitignore_path.read_text(encoding="utf-8") if gitignore_path.is_file() else ""
    for pattern in ("__pycache__/", "*.pyc"):
        if pattern not in existing_gi:
            existing_gi = existing_gi.rstrip("\n") + f"\n{pattern}\n"
    gitignore_path.write_text(existing_gi, encoding="utf-8")

    # Convert agents to official Antigravity agent schema
    agents_dir = dest_root / "agents"
    agents_dir.mkdir(parents=True, exist_ok=True)
    (agents_dir / "poteto-agent.md").write_text(POTETO_AGENT_TEMPLATE, encoding="utf-8")
    comment_sicko = agents_dir / "comment-sicko.md"
    if comment_sicko.is_file():
        updated = _inject_agent_frontmatter(
            comment_sicko.read_text(encoding="utf-8"),
            subagent=True,
            main_agent=True,
        )
        comment_sicko.write_text(updated, encoding="utf-8")

    # Maintain adapter rule
    rules_dir = dest_root / "rules"
    rules_dir.mkdir(parents=True, exist_ok=True)
    (rules_dir / "antigravity-adapter.md").write_text(ADAPTER_RULE, encoding="utf-8")

    # Write official Antigravity plugin.json
    official_manifest = {
        "$schema": "https://antigravity.google/schemas/v1/plugin.json",
        "name": "pstack-agy-plugin",
        "displayName": "pstack",
        "version": version,
        "description": (
            "Rigorous agent workflows, engineering principles, and multi-agent playbooks "
            "for Antigravity, synced from cursor/plugins/pstack."
        ),
        "logo": "assets/logo.png",
        "suggestedPrompts": [
            "Use /poteto-mode to tackle a bug or feature with rigorous engineering principles",
            "Use /poteto-help to find the right pstack skill or playbook for my task",
            "Use /interrogate to review my current diff across multiple perspectives",
        ],
        "author": {"name": "Lauren Tan (adapted for Antigravity)"},
        "homepage": TARGET_REPO_URL,
        "repository": TARGET_REPO_URL,
        "license": str(upstream_manifest.get("license") or "MIT"),
        "keywords": keywords,
    }
    (dest_root / "plugin.json").write_text(
        json.dumps(official_manifest, indent=2) + "\n",
        encoding="utf-8",
    )
    return official_manifest


def validate_and_install(agy_bin: str) -> None:
    """Run strict Antigravity plugin validation and reinstall globally."""
    val = _run([agy_bin, "plugin", "validate", "--strict", str(REPO_ROOT)], timeout=60)
    if val.returncode != 0:
        raise RuntimeError(f"agy plugin validate --strict failed:\n{val.stdout}\n{val.stderr}")
    inst = _run([agy_bin, "plugin", "install", str(REPO_ROOT)], timeout=60)
    if inst.returncode != 0:
        raise RuntimeError(f"agy plugin install failed:\n{inst.stdout}\n{inst.stderr}")


def _contextual_fallback_tips(changed_files: list[dict[str, Any]]) -> list[str]:
    names = " ".join(f["filename"] for f in changed_files)
    tips: list[str] = []
    if "statechart" in names:
        tips.append("Run `/statechart` on complex stateful flows before coding so transitions and invariants are locked down.")
    if "poteto-mode" in names or "playbooks" in names:
        tips.append("Start non-trivial tasks with `/poteto-mode <goal + verification check>` so it selects the right playbook automatically.")
    if "principle-" in names:
        tips.append("Steer an agent mid-task by naming a principle directly (e.g. `apply principle-laziness-protocol`).")
    if not tips:
        tips.append("Use `/poteto-help <question>` whenever you're unsure which pstack skill or playbook fits your current task.")
    tips.append("Run `/interrogate` on a branch diff before opening a PR to catch edge cases from multiple model perspectives.")
    return tips[:3]


def build_daily_report(
    *,
    agy_bin: str,
    prev_version: str,
    new_version: str,
    commits: list[dict[str, Any]],
    changed_files: list[dict[str, Any]],
    use_llm: bool = True,
) -> str:
    """Build a concise Markdown report summarizing upstream changes and usage tips."""
    commit_lines = "\n".join(f"- `{c['sha'][:7]}` {c['message']}" for c in commits[:10]) or "- (upstream commit details unavailable)"
    file_lines = "\n".join(
        f"- `{f['filename']}` ({f['status']}, +{f['additions']}/-{f['deletions']})"
        for f in changed_files[:20]
    ) or "- (file diff unavailable)"

    summary_bullets: list[str] = []
    tips: list[str] = []

    if use_llm and commits:
        prompt = (
            "Summarize this upstream update to the `pstack` Antigravity plugin and give 2-3 practical tips for using the updated or related pstack skills in `agy`.\n"
            f"Previous version: {prev_version} -> New version: {new_version}\n\n"
            f"Commits:\n{commit_lines}\n\nChanged files:\n{file_lines}\n\n"
            "Return concise, plain-English bullets (no fluff)."
        )
        cmd = [
            agy_bin,
            "-p",
            prompt,
            "--output-format",
            "json",
            "--json-schema",
            json.dumps(REPORT_SCHEMA),
            "--disable-slash-commands",
            "--print-timeout",
            "90s",
        ]
        try:
            proc = _run(cmd, cwd=REPO_ROOT, timeout=105)
            if proc.returncode == 0:
                envelope = json.loads(proc.stdout)
                structured = envelope.get("structured_output")
                if not isinstance(structured, dict):
                    structured = json.loads(envelope.get("response", "{}"))
                summary_bullets = [str(x).strip() for x in (structured.get("summary_bullets") or []) if str(x).strip()][:5]
                tips = [str(x).strip() for x in (structured.get("tips") or []) if str(x).strip()][:3]
        except Exception as exc:
            logger.warning("LLM report summary failed, using deterministic fallback: %s", exc)

    if not summary_bullets:
        summary_bullets = [f"`{c['sha'][:7]}` — {c['message']}" for c in commits[:5]]
        if changed_files:
            touched = ", ".join(f"`{f['filename']}`" for f in changed_files[:6])
            summary_bullets.append(f"Updated {len(changed_files)} file(s): {touched}")
    if not tips:
        tips = _contextual_fallback_tips(changed_files)

    ver_line = f"`{prev_version}` → `{new_version}`" if prev_version != new_version else f"`{new_version}` (new upstream commits)"
    lines = [
        "**pstack-agy-plugin Synced Upstream Updates**",
        f"Version: {ver_line} · {len(commits)} upstream commit(s)",
        "",
        "**What Updated**",
        *[f"• {b}" for b in summary_bullets],
        "",
        "**Tips for You**",
        *[f"• {t}" for t in tips],
        "",
        f"Repo: {TARGET_REPO_URL}",
    ]
    return "\n".join(lines)


def _load_env_file(env_path: Path) -> dict[str, str]:
    vals: dict[str, str] = {}
    if not env_path.is_file():
        return vals
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        vals[k.strip()] = v.strip().strip('"').strip("'")
    return vals


def send_telegram_report(markdown_text: str, tg_bot_dir: Path = DEFAULT_TG_BOT_DIR) -> None:
    """Send Markdown report to the configured Telegram user via agy-tg-bot credentials."""
    env = _load_env_file(tg_bot_dir / ".env")
    token = os.environ.get("TELEGRAM_BOT_TOKEN") or env.get("TELEGRAM_BOT_TOKEN", "")
    allowed = os.environ.get("ALLOWED_USER_IDS") or env.get("ALLOWED_USER_IDS", "")
    chat_id = allowed.split(",")[0].strip() if allowed else ""
    if not token or not chat_id:
        raise RuntimeError("Missing TELEGRAM_BOT_TOKEN or ALLOWED_USER_IDS in agy-tg-bot/.env")

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    chunks_payloads: list[dict[str, Any]] = []

    if (tg_bot_dir / "tg_entities.py").is_file():
        sys.path.insert(0, str(tg_bot_dir))
        try:
            from tg_entities import entities_to_api_dicts, format_markdown_chunks

            for chunk_text, chunk_entities in format_markdown_chunks(markdown_text):
                chunks_payloads.append(
                    {
                        "chat_id": chat_id,
                        "text": chunk_text,
                        "entities": entities_to_api_dicts(chunk_entities),
                    }
                )
        except Exception as exc:
            logger.warning("tg_entities formatting unavailable (%s); falling back to plain text", exc)

    if not chunks_payloads:
        chunks_payloads.append({"chat_id": chat_id, "text": markdown_text[:4096]})

    for payload in chunks_payloads:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            if resp.status != 200:
                raise RuntimeError(f"Telegram API returned status {resp.status}")
    logger.info("Sent Telegram report to chat %s", chat_id)


def git_commit_and_push(message: str) -> bool:
    """Commit staged/modified files if dirty and push to origin main."""
    status = _run(["git", "status", "--porcelain"], cwd=REPO_ROOT)
    if not status.stdout.strip():
        logger.info("No repository file changes to commit.")
        return False
    add = _run(["git", "add", "-A"], cwd=REPO_ROOT)
    if add.returncode != 0:
        raise RuntimeError(f"git add failed: {add.stderr}")
    commit = _run(["git", "commit", "-m", message], cwd=REPO_ROOT)
    if commit.returncode != 0:
        raise RuntimeError(f"git commit failed: {commit.stderr}")
    push = _run(["git", "push", "origin", "main"], cwd=REPO_ROOT, timeout=60)
    if push.returncode != 0:
        raise RuntimeError(f"git push failed: {push.stderr}")
    return True


def sync_upstream(
    *,
    apply_sync: bool,
    force: bool,
    notify: bool,
    dry_run_notify: bool,
    agy_bin: str,
    use_llm: bool,
) -> int:
    """Check upstream cursor/plugins/pstack and optionally sync, push, install, and notify."""
    state = load_state()
    prev_sha = state.get("upstream_sha", "")
    prev_version = state.get("upstream_version", "unknown")

    commits = fetch_upstream_commits(limit=20)
    if not commits:
        raise RuntimeError("No commits returned for upstream pstack/")
    latest = commits[0]
    latest_sha = latest["sha"]

    new_commits: list[dict[str, Any]] = []
    for c in commits:
        if c["sha"] == prev_sha:
            break
        new_commits.append(c)

    if not new_commits and not force:
        logger.info("Already up to date at %s (%s)", prev_sha[:7], prev_version)
        return 0

    logger.info("Upstream updates detected: %s -> %s (%d new commit(s))", prev_sha[:7], latest_sha[:7], len(new_commits))
    changed_files = fetch_changed_files(prev_sha, latest_sha)

    if not apply_sync:
        for c in new_commits:
            print(f"{c['sha'][:7]} {c['date']} {c['message']}")
        return 0

    with tempfile.TemporaryDirectory(prefix="pstack-sync-") as tmp:
        clone_dir = Path(tmp) / "cursor-plugins"
        clone = _run(["gh", "repo", "clone", UPSTREAM_REPO, str(clone_dir), "--", "--depth", "1"], timeout=120)
        if clone.returncode != 0:
            raise RuntimeError(f"gh repo clone failed: {clone.stderr}")
        manifest = convert_pstack_tree(clone_dir / UPSTREAM_SUBPATH, REPO_ROOT)

    new_version = manifest["version"]
    save_state(
        {
            "upstream_repo": UPSTREAM_REPO,
            "upstream_subpath": UPSTREAM_SUBPATH,
            "upstream_sha": latest_sha,
            "upstream_date": latest["date"],
            "upstream_version": new_version,
            "upstream_message": latest["message"],
            "last_synced_at": _utc_now_iso(),
        }
    )

    validate_and_install(agy_bin)
    git_commit_and_push(f"sync(pstack): {new_version} ({latest_sha[:7]})")

    if notify or dry_run_notify:
        report = build_daily_report(
            agy_bin=agy_bin,
            prev_version=prev_version,
            new_version=new_version,
            commits=new_commits or [latest],
            changed_files=changed_files,
            use_llm=use_llm,
        )
        if dry_run_notify:
            print("=== DRY-RUN REPORT ===")
            print(report)
        if notify:
            send_telegram_report(report)

    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Check and sync upstream cursor/plugins/pstack into pstack-agy-plugin.")
    parser.add_argument("--check", action="store_true", help="Only check for upstream updates (default).")
    parser.add_argument("--sync", action="store_true", help="Sync updates, validate, push to GitHub, and reinstall.")
    parser.add_argument("--force", action="store_true", help="Run conversion/install even if upstream SHA matches.")
    parser.add_argument("--notify", action="store_true", help="Send Telegram report via agy-tg-bot when updates sync.")
    parser.add_argument("--dry-run-notify", action="store_true", help="Print the generated report without sending Telegram.")
    parser.add_argument("--no-llm", action="store_true", help="Skip agy LLM summarization when generating the report.")
    parser.add_argument("--agy-bin", default=DEFAULT_AGY_BIN, help="Path to agy binary.")
    args = parser.parse_args()

    try:
        return sync_upstream(
            apply_sync=args.sync,
            force=args.force,
            notify=args.notify,
            dry_run_notify=args.dry_run_notify,
            agy_bin=args.agy_bin,
            use_llm=not args.no_llm,
        )
    except Exception as exc:
        logger.exception("pstack sync failed: %s", exc)
        if args.notify:
            try:
                send_telegram_report(
                    f"**pstack-agy-plugin Sync Failed**\n\nError: `{exc}`\nRepo: {TARGET_REPO_URL}"
                )
            except Exception:
                logger.exception("Also failed to send failure alert to Telegram")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
