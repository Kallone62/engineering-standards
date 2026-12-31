"""A project agent starts with an empty desk: its role, its job and what was chosen for that job.

Personal plugins, skills, connectors and instructions belong to the user's own
conversations. In project sessions they cost tens of thousands of tokens and
contradict the role. The orchestrator names the skill or tool a job needs and the
engine puts only that in front of the agent.
"""
import json
import os
from pathlib import Path
import subprocess
import tomllib

import hook_config

# Without TaskStop an agent can start a preview server but never close it, and its session cannot end.
TOOLS = "Read,Write,Edit,Bash,PowerShell,Grep,Glob,TaskStop"
EFFORTS = ("low", "medium", "high", "xhigh")
# The user: Sonnet and Sol on medium already do most of their work. Strong models keep the user's own setting.
USUAL_EFFORT = {"sonnet": "medium", "gpt-6.2-sol": "medium"}
PERSONAL = ("hooks", "enabledPlugins", "extraKnownMarketplaces")
STATE = Path("engineering-state")
# The engine's own shelf in the installation directory. The user decides what is on it.
SHELF = Path(__file__).resolve().parent.parent / "skills"
GRAPH, DOCS, BROWSER, WEB = "codebase-memory-mcp", "context7", "playwright", "web"
WEB_TOOLS = "WebSearch,WebFetch"  # Built into the host, so it is no connector.
# Only code nobody planned here needs a map; every job of our own plan already names its files.
LARGE_CODE = 50
# What a reviewer may ask the map: tools that only read it, and none that hands out source text, because the map also knows the
# user's other projects. detect_changes stays out: it compares whole branches, not the reviewed work, and starts Git itself.
GRAPH_READS = ("list_projects", "search_graph", "trace_path", "check_index_coverage")
USES = {
    GRAPH: "codebase-memory-mcp (kodda ilgili yeri ve değişikliğin etkisini bulur)",
    DOCS: "context7 (kullandığın kütüphanenin veya API'nin güncel belgesi)",
    BROWSER: "playwright (ürünü gerçek tarayıcıda aç, kullan ve görüntüsüne bak; kendi tarayıcı betiğini yazma)"}
SERVERS = (
    "Ürünü denemek için sunucu açarsan: yalnız sözleşmende veya kullanıcının kararlarında bu projeye ayrılan portları kullan; öteki "
    "portlardaki programlar başka işlere aittir, onlara dokunma. Ortam değişkeni atayan kabuk komutu (Bash `AD=değer komut`, PowerShell `$env:AD=`) onay ister ve bu "
    "oturumda onaylayan yok; değişkenleri proje dışında geçici bir dosyaya yazıp sunucuyu `node --env-file=<dosya> ...` ile ya da "
    "değişkenleri kendi içinde atayan küçük bir başlatıcı betikle aç. Başlattığın her sunucuyu işini bitirmeden kendin kapat (arkada "
    "çalışanı Claude'da TaskStop ile) ve portun boşaldığını gör; açık kalan sunucu sonraki işlerin portunu tutar.")
# How the user's own words open in the text of a job. A model uses best what stands at the beginning and the end of a long text, so
# the words come last, right before what counts as done; whatever is added to the text later goes in front of them.
OWN_WORDS = "Kullanıcının kendi sözleri, karar dosyasından aynen."
CODE = (".py", ".js", ".ts", ".tsx", ".jsx", ".rs", ".go", ".cs", ".java", ".kt", ".php", ".rb", ".swift", ".c", ".cpp",
        ".dart", ".vue", ".svelte")


def read_object(path):
    value = json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else {}
    if not isinstance(value, dict):
        raise ValueError("Ayar dosyası okunamadı: " + path.name)
    return value


def claude_home():
    return hook_config.global_dirs(Path.home().resolve())["claude"]


def codex_home():
    return hook_config.global_dirs(Path.home().resolve())["codex"]


def connectors():
    """MCP servers the user has connected to Claude at user level, by name."""
    return read_object(claude_home().with_name(".claude.json")).get("mcpServers", {})


def main_checkout(repo):
    """Claude Code trusts a worktree through its main checkout."""
    from lifecycle.storage import git
    try:
        common = Path(os.fsdecode(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir").rstrip(b"\r\n")))
    except (OSError, ValueError, subprocess.SubprocessError):
        return repo
    return common.parent if common.name == ".git" else repo


def require_trust(repo):
    """Until its owner trusts a folder, Claude Code ignores the folder's own allow list, and nobody can approve anything in our sessions.

    Only reads the user's record (code.claude.com/docs/en/permissions, "Workspace trust"); trusting is the owner's step.
    "Trusting a parent folder doesn't count for allow rules": the dialog appears again in the project, so its own record will come."""
    def place(path):
        return os.path.normcase(os.path.normpath(path))
    home, main = claude_home(), main_checkout(repo)
    try:
        given = read_object(repo / ".claude" / "settings.json").get("permissions", {})
        records = [read_object(path) for path in (home / ".claude.json", home.with_name(".claude.json")) if path.is_file()]
        if not records or not (given.get("allow") or given.get("additionalDirectories")):
            return
        trusted = {place(name) for record in records for name, row in record.get("projects", {}).items()
                   if row.get("hasTrustDialogAccepted")}
    except (OSError, ValueError, AttributeError):
        return  # A record nobody can read says nothing about trust.
    if not trusted & {place(repo), place(main)}:
        raise ValueError(f"Claude Code'da {main.as_posix()} klasörüne henüz güven verilmemiş. Bu yüzden projenin izin listesi "
                         "(.claude/settings.json) yok sayılır ve oturumlar kimsenin veremeyeceği onayı bekler. Güveni yalnız sen "
                         "verebilirsin: bu klasörde bir kez `claude` yazıp aç, güven sorusunu kabul et ve çık; sonra aynı komutu "
                         "yeniden çalıştır.")


def require_codex_trust(repo):
    """In a folder without its owner's trust Codex opens read-only, and nobody can approve a single write in our sessions.

    Only reads the user's record, by the names Codex itself looks up: the folder, then its main checkout; a folder above
    counts for nothing. Whoever set the sandbox for every folder needs no trust, unless they refused this one."""
    def place(path):  # Codex folds the case on Windows and nothing else.
        return str(path).lower() if os.name == "nt" else str(path)
    config, main = codex_home() / "config.toml", main_checkout(repo)
    try:
        record = tomllib.loads(config.read_text(encoding="utf-8-sig")) if config.is_file() else {}
        known = {place(name): row["trust_level"] for name, row in record.get("projects", {}).items() if "trust_level" in row}
    except (OSError, ValueError, AttributeError, TypeError):
        return  # A record nobody can read says nothing about trust.
    level = next((known[name] for name in map(place, (repo, main)) if name in known), None)
    if level == "trusted" or level is None and (record.get("sandbox_mode") or record.get("default_permissions")):
        return
    name = json.dumps(str(main), ensure_ascii=False)
    if level:
        said = "klasörü için `untrusted` yazılı. Bu yüzden Codex oradaki komut ve yazmalar için kimsenin veremeyeceği onayı bekler."
    else:
        said = "klasörüne güven verilmemiş. Bu yüzden Codex oturumu orada hiçbir dosyaya yazamaz ve kimsenin veremeyeceği onayı bekler."
    how = (f"{config} dosyasında bu klasör için yazan trust_level değerini \"trusted\" yap" if level else
           "bu klasörde bir kez `codex` yazıp aç, güven sorusunu kabul et ve çık (`codex` komutu yoksa "
           f"{config} dosyasının sonuna şu iki satırı ekle: [projects.{name}] ve altına trust_level = \"trusted\")")
    raise ValueError(f"Codex'te {main.as_posix()} {said} Güveni yalnız sen verebilirsin: {how}; sonra aynı komutu yeniden çalıştır.")


def require_trusts(repo, harnesses):
    for harness, check in (("claude", require_trust), ("codex", require_codex_trust)):
        if harness in harnesses:
            check(repo)


def skills():
    return {path.parent.name: path for path in sorted(SHELF.glob("*/SKILL.md"))} if SHELF.is_dir() else {}


def menu():
    """What the orchestrator may put in front of a job, in one line each."""
    return (f"Raftaki skill'ler ({SHELF.as_posix()}): " + (", ".join(skills()) or "henüz yok")
            + ". Verilebilecek araçlar: " + ", ".join(connectors()) + ".")


def chosen(row):
    """The skills and tools the orchestrator named for one job; unknown names never pass silently."""
    result = []
    for field, known in (("skiller", skills()), ("araclar", {**connectors(), WEB: None})):
        names = row.get(field, [])
        if not isinstance(names, list) or any(name not in known for name in names):
            raise ValueError(f"{row['id']}: {field} alanında bulunmayan ad var. Olanlar: "
                             + (", ".join(item for item in known if item != WEB) or "yok"))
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


def large_code(repo):
    from lifecycle.storage import git
    names = git(repo, "ls-files", "--cached", "--others", "--exclude-standard", "-z").decode("utf-8", "replace")
    return sum(name.endswith(CODE) for name in names.split("\0")) >= LARGE_CODE


def tools_of(repo, row, rows):
    """The role's usual tools, or exactly what the orchestrator wrote for this job."""
    if row is None:  # The orchestrator writes no code.
        usual = [GRAPH] if large_code(repo) else []
    elif "araclar" in row:
        # An older plan may still name the web; a job never gets it, only what the planner wrote down for it.
        return [name for name in chosen(row)[1] if name != WEB or row.get("tur", "urun") != "urun"]
    elif row.get("tur") == "duzeltme":  # A repair works on the desk of the job it repairs.
        return tools_of(repo, rows[row["depends_on"][0]], rows)
    elif row.get("tur", "urun") == "urun":
        usual = [DOCS]
    else:  # An audit looks at the product the way its maker did.
        usual = [BROWSER] if any(BROWSER in other.get("araclar", []) for other in rows.values()) else []
    return [name for name in usual if name in connectors()]


def desk(repo, row, rows):
    """What the launcher needs: tool names and the folders of the chosen skills. No row is a planning turn."""
    papers = chosen(row)[0] if row else {}
    return {"araclar": tools_of(repo, row, rows), "klasorler": [str(path.parent) for path in papers.values()],
            "dusunme": row.get("dusunme") if row else None}


def before_words(constraints, lines):
    place = next((number for number, text in enumerate(constraints) if text.startswith(OWN_WORDS)), len(constraints))
    return [*constraints[:place], *lines, *constraints[place:]]


def with_choices(repo, spec, row, rows):
    """Point the agent at what lies on its desk."""
    tools = tools_of(repo, row, rows)
    lines = [f"Bu iş için seçilen skill: {name} ({path.as_posix()}). Başlamadan önce oku, işine yarayan kısmını kullan. "
             "Kullanıcının kararlarıyla çelişirse kararlar geçerlidir." for name, path in chosen(row)[0].items()]
    if tools:
        lines.append("Bu iş için açılan araçlar: " + "; ".join(USES.get(name, name) for name in tools) + ".")
    lines.append(SERVERS)
    return {**spec, "constraints": before_words(spec["constraints"], lines)}


def browser_args(root, server):
    """A fresh profile, and no automatically named files in the product's folder."""
    return [*server["args"], "--isolated", "--output-dir", str(root / STATE / "browser")]


def codex_server(name, options):
    return [part for key, value in options.items()
            for part in ("-c", f"mcp_servers.{name}.{key}=" + json.dumps(value, ensure_ascii=False))]


def codex_browser(root, desk):
    """Codex reads its own connector list; it is lent the user's browser for this session only."""
    server = connectors().get(BROWSER, {}) if BROWSER in desk.get("araclar", []) else {}
    if "command" not in server or "args" not in server:
        return []
    return codex_server(BROWSER, {"command": server["command"], "args": browser_args(root, server), "startup_timeout_sec": 60,
                                  "default_tools_approval_mode": "approve"})


def review_graph(repo):
    """The map of a large project for its reviewer; None leaves the review as it is without one."""
    try:
        server = connectors().get(GRAPH, {})
        return server if "command" in server and large_code(repo) else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def codex_graph(server):
    """The connector and the variables of its own that Codex must run with: the command line may only name them.

    Codex hands a connector only the variables it is told to; without the first two the map's own folder is not found.
    Codex itself and its commands see these variables too, so only the map's own settings go along, never a PATH or a key."""
    env = {name: value for name, value in server.get("env", {}).items() if name.startswith("CBM_")}
    names = list(dict.fromkeys(("CBM_CACHE_DIR", "CBM_RUNTIME_DIR", *env)))
    return codex_server(GRAPH, {"command": server["command"], "args": server.get("args", []), "enabled_tools": GRAPH_READS,
                                "env_vars": names, "default_tools_approval_mode": "approve"}), env


def claude_graph(server):
    """The connector, the tools that may run without a question, and the variables that hold its keys."""
    env = {}
    servers = {"mcpServers": {GRAPH: without_secrets(GRAPH, server, env)}}
    return ["--mcp-config", json.dumps(servers)], [f"mcp__{GRAPH}__{name}" for name in GRAPH_READS], env


def claude_options(root, desk):
    """Fixed options and extra environment. The user's permission rules and preferences stay."""
    home = claude_home()
    kept = {key: value for key, value in read_object(home / "settings.json").items() if key not in PERSONAL}
    permissions = dict(kept.get("permissions", {}))
    linked = [name for name in desk["araclar"] if name != WEB]
    web = WEB_TOOLS.split(",") if WEB in desk["araclar"] else []
    permissions["allow"] = [*permissions.get("allow", []), *("mcp__" + name for name in linked), *web]
    settings = {**kept, "permissions": permissions,
                "hooks": json.loads(hook_config.render(root, "claude", None, global_lifecycle=True))["hooks"],
                "claudeMdExcludes": [*kept.get("claudeMdExcludes", []), home.as_posix() + "/CLAUDE.md",
                                     home.as_posix() + "/rules/**"]}
    env, known = {}, connectors()
    servers = {name: without_secrets(name, known[name], env) for name in linked}
    if "args" in servers.get(BROWSER, {}):
        servers[BROWSER]["args"] = browser_args(root, servers[BROWSER])
    argv = ["--setting-sources", "project,local", "--strict-mcp-config", "--disable-slash-commands", "--tools",
            ",".join([TOOLS, *web])]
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
    if state.get("desk") is None or state["harness"] not in ("claude", "codex"):
        return (), {}
    effort = state["desk"].get("dusunme") or USUAL_EFFORT.get(state.get("model"))
    if state["harness"] == "codex":
        # Codex searches the web unless told otherwise; only jobs carry a record of their own.
        web = ("-c", 'web_search="disabled"') if "kayit" in state["desk"] or state["desk"].get("websiz") else ()
        return (*(("-c", "model_reasoning_effort=" + effort) if effort else ()), *web, *codex_browser(root, state["desk"])), {}
    argv, env = claude_options(root, state["desk"])
    return [*argv, *(["--effort", effort] if effort else [])], env
