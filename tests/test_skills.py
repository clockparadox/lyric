import os
import sys
import tempfile
import textwrap
import pytest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src", "back", "mcp_server", "skills"))

import main as skills_server


def _write_skill(dirpath: Path, name: str, content: str) -> Path:
    filepath = dirpath / f"{name}.md"
    filepath.write_text(textwrap.dedent(content).strip(), encoding="utf-8")
    return filepath


class TestParseSkillFile:
    def test_parse_with_description_colon(self, tmp_path):
        filepath = _write_skill(
            tmp_path,
            "test-skill",
            """
            # test-skill
            description: A test skill for unit testing
            Some more content here.
            """,
        )
        result = skills_server._parse_skill_file(filepath)
        assert result is not None
        assert result["name"] == "test-skill"
        assert result["description"] == "A test skill for unit testing"
        assert "Some more content here" in result["content"]

    def test_parse_with_fullwidth_colon(self, tmp_path):
        filepath = _write_skill(
            tmp_path,
            "debug",
            """
            # debug
            description：调试用技能
            Debug instructions.
            """,
        )
        result = skills_server._parse_skill_file(filepath)
        assert result is not None
        assert result["name"] == "debug"
        assert result["description"] == "调试用技能"

    def test_parse_title_different_from_name(self, tmp_path):
        filepath = _write_skill(
            tmp_path,
            "shell-expert",
            """
            # Shell Expert Skill
            description: Expert shell commands
            Instructions here.
            """,
        )
        result = skills_server._parse_skill_file(filepath)
        assert result is not None
        assert result.get("title") == "Shell Expert Skill"

    def test_parse_no_description(self, tmp_path):
        filepath = _write_skill(
            tmp_path,
            "minimal",
            """
            # minimal
            Just content, no description tag.
            """,
        )
        result = skills_server._parse_skill_file(filepath)
        assert result is not None
        assert result["name"] == "minimal"
        assert result["description"] == ""

    def test_parse_description_with_quotes(self, tmp_path):
        filepath = _write_skill(
            tmp_path,
            "quoted",
            """
            # quoted
            description: "A description with quotes inside"
            Body text.
            """,
        )
        result = skills_server._parse_skill_file(filepath)
        assert result is not None
        assert result["description"] == "A description with quotes inside"

    def test_parse_nonexistent_file(self):
        result = skills_server._parse_skill_file(Path("/nonexistent/file.md"))
        assert result is None

    def test_parse_empty_file(self, tmp_path):
        filepath = _write_skill(
            tmp_path,
            "empty",
            "",
        )
        result = skills_server._parse_skill_file(filepath)
        assert result is not None
        assert result["name"] == "empty"
        assert result["description"] == ""
        assert result["content"] == ""


class TestGetSkillsDir:
    def test_default_skills_dir(self):
        d = skills_server._get_skills_dir()
        assert d.name == "skills"

    def test_custom_env_var(self, tmp_path, monkeypatch):
        monkeypatch.setenv("SKILLS_DIR", str(tmp_path))
        d = skills_server._get_skills_dir()
        assert d == tmp_path

    def test_custom_env_var_not_exist(self, tmp_path, monkeypatch):
        nonexistent = tmp_path / "nonexistent"
        monkeypatch.setenv("SKILLS_DIR", str(nonexistent))
        d = skills_server._get_skills_dir()
        assert d == nonexistent


class TestListSkills:
    def test_list_skills_sorts_results(self, tmp_path, monkeypatch):
        monkeypatch.setenv("SKILLS_DIR", str(tmp_path))
        _write_skill(tmp_path, "z-skill", "# z-skill\ndescription: last")
        _write_skill(tmp_path, "a-skill", "# a-skill\ndescription: first")

        result = skills_server.list_skills()
        assert len(result) == 2
        assert result[0]["name"] == "a-skill"
        assert result[1]["name"] == "z-skill"

    def test_list_skills_empty_dir(self, tmp_path, monkeypatch):
        monkeypatch.setenv("SKILLS_DIR", str(tmp_path))
        result = skills_server.list_skills()
        assert result == []

    def test_list_skills_nonexistent_dir(self, monkeypatch):
        monkeypatch.setenv("SKILLS_DIR", "/nonexistent/path")
        result = skills_server.list_skills()
        assert result == []

    def test_list_skills_returns_required_fields(self, tmp_path, monkeypatch):
        monkeypatch.setenv("SKILLS_DIR", str(tmp_path))
        _write_skill(
            tmp_path,
            "example",
            "# example\ndescription: An example skill",
        )
        result = skills_server.list_skills()
        assert len(result) == 1
        assert set(result[0].keys()) == {"name", "description", "file"}
        assert result[0]["name"] == "example"
        assert result[0]["description"] == "An example skill"
        assert result[0]["file"] == "example.md"

    def test_list_skips_non_md_files(self, tmp_path, monkeypatch):
        monkeypatch.setenv("SKILLS_DIR", str(tmp_path))
        _write_skill(tmp_path, "valid", "# valid\ndescription: ok")
        (tmp_path / "readme.txt").write_text("not a md")
        result = skills_server.list_skills()
        assert len(result) == 1


class TestLoadSkill:
    def test_load_existing_skill(self, tmp_path, monkeypatch):
        monkeypatch.setenv("SKILLS_DIR", str(tmp_path))
        content = "# demo\ndescription: Demo skill\n\nDemo instructions."
        _write_skill(tmp_path, "demo", content)
        result = skills_server.load_skill("demo")
        assert result == content.strip()

    def test_load_nonexistent_skill(self, tmp_path, monkeypatch):
        monkeypatch.setenv("SKILLS_DIR", str(tmp_path))
        result = skills_server.load_skill("nonexistent")
        assert "不存在" in result
        assert "可用的技能" in result

    def test_load_nonexistent_skill_no_skills_available(self, tmp_path, monkeypatch):
        monkeypatch.setenv("SKILLS_DIR", str(tmp_path))
        result = skills_server.load_skill("anything")
        assert "(无)" in result

    def test_load_skill_preserves_content(self, tmp_path, monkeypatch):
        monkeypatch.setenv("SKILLS_DIR", str(tmp_path))
        content = textwrap.dedent("""
        # my-skill
        description: my description
        
        ## Instructions
        Step 1: Do this.
        Step 2: Do that.
        """).strip()
        _write_skill(tmp_path, "my-skill", content)
        result = skills_server.load_skill("my-skill")
        assert "Step 1: Do this." in result
        assert "Step 2: Do that." in result


def test_sample_skills_exist():
    skills_dir = Path(__file__).parent.parent / "src" / "back" / "skills"
    md_files = list(skills_dir.glob("*.md"))
    assert len(md_files) == 4
    names = {f.stem for f in md_files}
    assert names == {"code-reviewer", "debugging", "brainstorming", "shell-expert"}


def test_sample_skills_parse():
    skills_dir = Path(__file__).parent.parent / "src" / "back" / "skills"
    for f in sorted(skills_dir.glob("*.md")):
        result = skills_server._parse_skill_file(f)
        assert result is not None, f"Failed to parse {f.name}"
        assert result["name"] == f.stem, f"Name mismatch in {f.name}"
        assert len(result["content"]) > 0, f"Empty content in {f.name}"
