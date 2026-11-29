"""Testes automatizados de governança garantindo ausência total de IA no projeto."""

from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]

_FORBIDDEN_AI_TOKENS = (
    "google-generativeai",
    "google-genai",
    "gemini_api_key",
    "gemini_model",
    "openai_api_key",
    "anthropic_api_key",
    "knowledge_chunks",
    "token_ledgers",
    "token_transactions",
    "aievaluation",
    "gemini",
    "langchain",
    "copiar prompt/skill",
    "copiar prompt",
)


def _iter_governed_files() -> list[Path]:
    targets: list[Path] = []
    for folder in ("src", "infra", ".github", "alembic/versions"):
        base = ROOT_DIR / folder
        if not base.exists():
            continue
        for file_path in base.rglob("*"):
            if not file_path.is_file():
                continue
            if "__pycache__" in file_path.parts or file_path.suffix == ".pyc":
                continue
            if file_path.name in ("tailwind.css", "htmx.min.js"):
                continue
            targets.append(file_path)
    for root_file in ("pyproject.toml", ".env.example", "PRD.md", "README.md"):
        p = ROOT_DIR / root_file
        if p.exists():
            targets.append(p)
    return targets


def test_zero_ai_references_across_codebase_and_infra() -> None:
    """Garante que nenhum código, template, migration, infra ou config possua resquícios de IA."""
    violations: list[str] = []
    for file_path in _iter_governed_files():
        content = file_path.read_text(encoding="utf-8", errors="ignore").lower()
        rel = file_path.relative_to(ROOT_DIR)
        for token in _FORBIDDEN_AI_TOKENS:
            if token in content:
                violations.append(f"{rel}: contém token proibido '{token}'")

    assert not violations, "Violações Zero-IA encontradas:\n" + "\n".join(violations)


def test_pyproject_enforces_strict_100_percent_coverage() -> None:
    """Assegura que a meta estrita de 100% de cobertura permaneça ativa em pyproject.toml."""
    pyproject = (ROOT_DIR / "pyproject.toml").read_text(encoding="utf-8")
    assert "fail_under = 100" in pyproject
    assert "boto3" not in pyproject
    assert "sqlalchemy" in pyproject
    assert "mangum" in pyproject
    assert "zstandard" in pyproject
