"""A project agent starts with an empty desk: its role, its job and what was chosen for that job.

Personal plugins, skills, connectors and instructions belong to the user's own
conversations. In project sessions they cost tens of thousands of tokens and
contradict the role. The orchestrator names the skill or tool a job needs and the
engine puts only that in front of the agent.
"""
import json
from pathlib import Path

import hook_config

TOOLS = "Read,Write,Edit,Bash,PowerShell,Grep,Glob"
PERSONAL = ("hooks", "enabledPlugins", "extraKnownMarketplaces")
STATE = Path("engineering-state")
# The engine's own shelf in the installation directory. The user decides what is on it.
SHELF = Path(__file__).resolve().parent.parent / "skills"
# What a planning turn may use to know the existing code and current documentation.
PLANNING = ("codebase-memory-mcp", "context7")


def read_object(path):
    value = json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else {}
    if not isinstance(value, dict):
        raise ValueError("Ayar dosyası okunamadı: " + path.name)
    return value


def claude_home():
    return hook_config.global_dirs(Path.home().resolve())["claude"]


def connectors():
    """MCP servers the user has connected to Claude at user level, by name."""
    return read_object(claude_home().with_name(".claude.json")).get("mcpServers", {})


def skills():
    return {path.parent.name: path for path in sorted(SHELF.glob("*/SKILL.md"))} if SHELF.is_dir() else {}


def menu():
    """What the orchestrator may put in front of a job, in one line each."""
    return (f"Raftaki skill'ler ({SHELF.as_posix()}): " + (", ".join(skills()) or "henüz yok")
            + ". Bağlı araçlar: " + (", ".join(connectors()) or "yok") + ".")


def chosen(row):
    """The skills and tools the orchestrator named for one job; unknown names never pass silently."""
    result = []
    for field, known in (("skiller", skills()), ("araclar", connectors())):
        names = row.get(field, [])
        if not isinstance(names, list) or any(name not in known for name in names):
            raise ValueError(f"{row['id']}: {field} alanında bulunmayan ad var. Olanlar: " + (", ".join(known) or "yok"))
        result.append({name: known[name] for name in names})
    return result


def without_secrets(name, server, env):
    """Keep keys out of the written file; Claude Code fills them from the process environment."""
    server = json.loads(json.dumps(server))
    for part in ("headers", "env"):
        for index, key in enumerate(server.get(part, {})):
            variable = f"ENGINEERING_{name}_{part}_{index}".upper().replace("-", "_")
            env[variable] = server[part][key]
            server[part][key] = "${" + variable + "}"
    return server


def desk(row):
    """What the launcher needs: tool names and the folders of the chosen skills. No row is a planning turn."""
    if row is None:
        return {"araclar": [name for name in PLANNING if name in connectors()], "klasorler": []}
    papers, tools = chosen(row)
    return {"araclar": list(tools), "klasorler": [str(path.parent) for path in papers.values()]}


def with_choices(spec, row):
    """Point the agent at what was chosen for it."""
    papers, tools = chosen(row)
    lines = [f"Bu iş için seçilen skill: {name} ({path.as_posix()}). Başlamadan önce oku, işine yarayan kısmını kullan. "
             "Kullanıcının kararlarıyla çelişirse kararlar geçerlidir." for name, path in papers.items()]
    if tools:
        lines.append("Bu iş için açılan araçlar: " + ", ".join(tools) + ".")
    return {**spec, "constraints": [*spec["constraints"], *lines]}


def claude_options(root, desk):
    """Fixed options and extra environment. The user's permission rules and preferences stay."""
    home = claude_home()
    kept = {key: value for key, value in read_object(home / "settings.json").items() if key not in PERSONAL}
    permissions = dict(kept.get("permissions", {}))
    permissions["allow"] = [*permissions.get("allow", []), *("mcp__" + name for name in desk["araclar"])]
    settings = {**kept, "permissions": permissions,
                "hooks": json.loads(hook_config.render(root, "claude", None, global_lifecycle=True))["hooks"],
                "claudeMdExcludes": [*kept.get("claudeMdExcludes", []), home.as_posix() + "/CLAUDE.md",
                                     home.as_posix() + "/rules/**"]}
    env, known = {}, connectors()
    servers = {name: without_secrets(name, known[name], env) for name in desk["araclar"]}
    argv = ["--setting-sources", "project,local", "--strict-mcp-config", "--disable-slash-commands", "--tools", TOOLS]
    for option, name, value in (("--settings", "clean-claude-settings.json", settings),
                                ("--mcp-config", "clean-claude-tools.json", {"mcpServers": servers})):
        path = root / STATE / name
        path.write_text(json.dumps(value, ensure_ascii=True, indent=1), encoding="utf-8")
        argv += [option, str(path)]
    for folder in desk["klasorler"]:
        argv += ["--add-dir", str(folder)]
    return argv, env


def session_options(root, state):
    """Only Project Engine sessions carry a desk; a goal the user starts alone keeps their own environment."""
    if state.get("desk") is None or state["harness"] != "claude":
        return (), {}
    return claude_options(root, state["desk"])
