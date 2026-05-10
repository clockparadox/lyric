import os
import re
from pathlib import Path
from typing import Dict, List, Optional
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("Skills", json_response=True)

SKILLS_DIR = Path(os.path.dirname(os.path.abspath(__file__))).parent.parent / "skills"


def _parse_skill_file(filepath: Path) -> Optional[Dict]:
    try:
        content = filepath.read_text(encoding="utf-8")
    except Exception:
        return None

    result = {
        "name": filepath.stem,
        "file": filepath.name,
        "description": "",
        "content": content.strip(),
    }

    lines = content.strip().split("\n")
    if lines and lines[0].startswith("# "):
        title = lines[0][2:].strip()
        if title != result["name"]:
            result["title"] = title

    for i, line in enumerate(lines):
        if i == 0 and line.startswith("# "):
            continue
        stripped = line.strip()
        if stripped.startswith("description:") or stripped.startswith("description："):
            sep = ":" if stripped.startswith("description:") else "："
            parts = stripped.split(sep, 1)
            if len(parts) > 1:
                result["description"] = parts[1].strip().strip("'").strip('"')
            break
        if stripped:
            break

    if not result["description"]:
        desc_match = re.search(
            r'^\s*description[：:]\s*(.+)$', content, re.MULTILINE | re.IGNORECASE
        )
        if desc_match:
            result["description"] = desc_match.group(1).strip().strip("'").strip('"')

    if not result["description"] and result.get("title"):
        result["description"] = result["title"]

    return result


def _get_skills_dir() -> Path:
    custom = os.environ.get("SKILLS_DIR")
    if custom:
        return Path(custom)
    return SKILLS_DIR


@mcp.tool()
def list_skills() -> List[Dict]:
    """
    列出所有可用的技能及其描述。技能是专业化的指令集，可以加载来帮助完成特定类型的任务。

    返回:
    技能列表，每个技能包含 name, description, file 字段
    """
    skills_dir = _get_skills_dir()
    if not skills_dir.is_dir():
        return []

    skills = []
    for f in sorted(skills_dir.glob("*.md")):
        parsed = _parse_skill_file(f)
        if parsed:
            skills.append({
                "name": parsed["name"],
                "description": parsed["description"],
                "file": parsed["file"],
            })
    return skills


@mcp.tool()
def load_skill(name: str) -> str:
    """
    加载指定技能的完整指令内容。当你需要专业化地处理某个领域的任务时使用。

    参数:
    name: 技能名称（不含.md扩展名），如 'code-reviewer', 'debugging', 'brainstorming', 'shell-expert'

    返回:
    技能的完整指令文本，可直接作为专业指导使用。如果技能不存在则返回错误信息。
    """
    skills_dir = _get_skills_dir()
    filepath = skills_dir / f"{name}.md"

    if not filepath.is_file():
        available = [f.stem for f in skills_dir.glob("*.md")] if skills_dir.is_dir() else []
        return f"技能 '{name}' 不存在。可用的技能: {', '.join(available) if available else '(无)'}"

    parsed = _parse_skill_file(filepath)
    if parsed is None:
        return f"无法读取技能 '{name}'"

    return parsed["content"]


if __name__ == "__main__":
    mcp.run(transport="stdio")
