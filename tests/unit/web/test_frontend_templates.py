"""Testes de integridade de templates Jinja2, abas RPG, JS FSRS-4.5 e CSS compilado."""

from pathlib import Path

from jinja2 import Environment, FileSystemLoader

ROOT_DIR = Path(__file__).resolve().parents[3]
TEMPLATES_DIR = ROOT_DIR / "src" / "adapters" / "web" / "templates"
STATIC_DIR = ROOT_DIR / "src" / "adapters" / "web" / "static"


def test_all_jinja2_templates_parse_without_syntax_errors() -> None:
    """Compila todos os templates HTML garantindo ausência de erros de sintaxe Jinja2."""
    env = Environment(loader=FileSystemLoader(str(TEMPLATES_DIR)), autoescape=True)
    html_files = list(TEMPLATES_DIR.rglob("*.html"))
    assert len(html_files) >= 12
    for tpl in html_files:
        rel_name = tpl.relative_to(TEMPLATES_DIR).as_posix()
        env.parse(tpl.read_text(encoding="utf-8"))
        assert rel_name


def test_base_template_has_four_dark_rpg_tabs() -> None:
    """Verifica presença das 4 abas RPG (Códice, Flashcards, Provações, Crônicas) em base.html."""
    base_html = (TEMPLATES_DIR / "base.html").read_text(encoding="utf-8")
    for route, label in (
        ("/study-maps", "Códice"),
        ("/flashcards", "Flashcards"),
        ("/questions/study", "Provações"),
        ("/performance", "Crônicas"),
    ):
        assert route in base_html
        assert label in base_html
    assert "grid-cols-4" in base_html


def test_flashcards_studio_js_and_compiled_css_integrity() -> None:
    """Garante integridade dos handlers de mídia/atalhos Anki em flashcards_studio.js e CSS."""
    studio_js = (STATIC_DIR / "js" / "flashcards_studio.js").read_text(encoding="utf-8")
    for expected in (
        "/api/v1/media/presign-upload",
        "/api/v1/flashcards",
        "/api/v1/decks/import-apkg",
        "MediaRecorder",
        "revealFlashcardAnswer",
        "replayFlashcardAudio",
    ):
        assert expected in studio_js

    css_file = STATIC_DIR / "css" / "tailwind.css"
    assert css_file.exists()
    assert css_file.stat().st_size > 10_000
