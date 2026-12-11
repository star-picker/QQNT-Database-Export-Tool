# ARK-1 skill

SKILL.md teaches an AI agent to operate a local ARK-1 checkout as a headless,
read-only tool. It wraps the local HTTP API and documents safe CLI fallbacks.

## Install

Copy or symlink this directory into your agent's skill directory, for example:

    # Claude Code / compatible agents
    mkdir -p ~/.claude/skills
    ln -s "$(pwd)/skills/ark1" ~/.claude/skills/ark1

Or copy it into a project-local .claude/skills/ark1.

## Use

Ask the agent to inspect or export QQ chat history, for example:

- "List my QQ groups and preview the last 20 messages from group X."
- "Search my group chats for 'invoice' and summarize the hits."
- "Export group X from 2026-01-01 to 2026-02-01 as JSON."

The agent should call skills/ark1/scripts/ark1_headless.py with --workdir
pointing at the decrypted databases.
