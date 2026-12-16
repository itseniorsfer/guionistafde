# Copyright 2026 Google LLC
"""Unit tests for the custom autorater evaluation metrics."""

from unittest.mock import MagicMock, patch

from tests.eval.script_dialogues_eval import _DialogueVerdict, evaluate as evaluate_dialogues
from tests.eval.script_length_eval import _PageLimitVerdict, evaluate as evaluate_length


def test_script_length_eval_logic() -> None:
    """Verifica que el autorater de extensión procese correctamente la respuesta."""
    sample_text = (
        "INT. OFICINA - DÍA\n\n"
        "JUAN\n"
        "Buenos días, licenciada.\n\n"
        "MARÍA\n"
        "Tome asiento, por favor.\n"
    )

    mock_verdict = _PageLimitVerdict(
        score=5,
        estimated_pages=0.5,
        explanation="El guion está muy por debajo del límite de 10 cuartillas.",
    )
    mock_response = MagicMock()
    mock_response.parsed = mock_verdict

    with patch("google.genai.Client") as mock_client_cls:
        mock_client = MagicMock()
        mock_client.models.generate_content.return_value = mock_response
        mock_client_cls.return_value = mock_client

        instance = {"prompt": "Escribe un cortometraje", "response": sample_text}
        result = evaluate_length(instance)

        assert result["score"] == 5
        assert "Páginas estimadas" in result["explanation"]
        assert mock_client.models.generate_content.called


def test_script_dialogues_eval_logic() -> None:
    """Verifica que el autorater de presencia de diálogos evalúe adecuadamente."""
    sample_text = (
        "INT. SALA - NOCHE\n\n"
        "CARLOS\n"
        "¿Dónde estuviste todo este tiempo?\n\n"
        "ELENA\n"
        "(titubea)\n"
        "No podía regresar.\n"
    )

    mock_verdict = _DialogueVerdict(
        score=5,
        dialogues_detected=True,
        format_adherence="Standard (CHARACTER over dialogue)",
        explanation="Presenta diálogos completos con nombres de personajes en mayúsculas.",
    )
    mock_response = MagicMock()
    mock_response.parsed = mock_verdict

    with patch("google.genai.Client") as mock_client_cls:
        mock_client = MagicMock()
        mock_client.models.generate_content.return_value = mock_response
        mock_client_cls.return_value = mock_client

        instance = {"prompt": "Escribe un guion con diálogos", "response": sample_text}
        result = evaluate_dialogues(instance)

        assert result["score"] == 5
        assert "Diálogos detectados: True" in result["explanation"]
        assert mock_client.models.generate_content.called
