import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from check_skill_content import check_skills_dir


class CheckSkillContentTest(unittest.TestCase):
    def test_real_repo_skills_pass(self) -> None:
        repo_root = pathlib.Path(__file__).resolve().parent.parent
        self.assertEqual(check_skills_dir(repo_root), [])

    def test_detects_broken_relative_link_and_ignores_code_examples(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            skill_dir = root / "skills" / "demo"
            (skill_dir / "references").mkdir(parents=True)
            (skill_dir / "references" / "real.md").write_text("# real\n", encoding="utf-8")
            (skill_dir / "SKILL.md").write_text(
                "\n".join(
                    [
                        "# demo",
                        "Valid: [ok](references/real.md#sec)",
                        "Inline example: `[ex](./missing-inline.md)`",
                        "```md",
                        "[fenced](./missing-fenced.md)",
                        "```",
                        "Placeholder: [mr](<relative>)",
                        "Broken: [bad](references/nope.md)",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            errors = check_skills_dir(root)
            self.assertEqual(
                errors,
                ["skills/demo/SKILL.md:8: broken relative link -> references/nope.md"],
            )

    def test_detects_client_specific_primitives_outside_code(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            skill_dir = root / "skills" / "demo"
            skill_dir.mkdir(parents=True)
            (skill_dir / "SKILL.md").write_text(
                "\n".join(
                    [
                        "# demo",
                        "Use AskUserQuestion to confirm.",
                        "Read .cursor/rules for defaults.",
                        "Inline `TodoWrite` is ignored.",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            errors = check_skills_dir(root)
            self.assertEqual(
                errors,
                [
                    "skills/demo/SKILL.md:2: client-specific primitive in shared skill -> AskUserQuestion",
                    "skills/demo/SKILL.md:3: client-specific primitive in shared skill -> .cursor/rules",
                ],
            )


if __name__ == "__main__":
    unittest.main()
