# Copyright 2026 Google LLC
"""Unit tests for the English custom autorater evaluation metrics."""

from unittest.mock import MagicMock, patch

from tests.eval.script_dialogues_eval import _DialogueVerdict, evaluate as evaluate_dialogues
from tests.eval.script_length_eval import _PageLimitVerdict, evaluate as evaluate_length


def test_script_length_eval_logic() -> None:
    """Verifies that the page-limit autorater parses structured verdicts properly."""
    sample_text = (
        "INT. OFFICE - DAY\n\n"
        "ALEX\n"
        "Good morning, Director.\n\n"
        "CLAIRE\n"
        "Close the door behind you.\n"
    )

    mock_verdict = _PageLimitVerdict(
        score=5,
        estimated_pages=0.5,
        explanation="The screenplay is well within the 10-page limit.",
    )
    mock_response = MagicMock()
    mock_response.parsed = mock_verdict

    with patch("google.genai.Client") as mock_client_cls:
        mock_client = MagicMock()
        mock_client.models.generate_content.return_value = mock_response
        mock_client_cls.return_value = mock_client

        instance = {"prompt": "Write a short film screenplay", "response": sample_text}
        result = evaluate_length(instance)

        assert result["score"] == 5
        assert "Estimated pages" in result["explanation"]
        assert mock_client.models.generate_content.called


def test_script_dialogues_eval_logic() -> None:
    """Verifies that the Fountain dialogue presence autorater parses structured verdicts properly."""
    sample_text = (
        "INT. LIVING ROOM - NIGHT\n\n"
        "MARA\n"
        "Where have you been all week?\n\n"
        "DEVON\n"
        "(hesitates)\n"
        "I couldn't come back until the logs cleared.\n"
    )

    mock_verdict = _DialogueVerdict(
        score=5,
        dialogues_detected=True,
        format_adherence="Standard (CHARACTER over dialogue)",
        explanation="Contains rich, properly formatted screenplay dialogue with ALL CAPS cues.",
    )
    mock_response = MagicMock()
    mock_response.parsed = mock_verdict

    with patch("google.genai.Client") as mock_client_cls:
        mock_client = MagicMock()
        mock_client.models.generate_content.return_value = mock_response
        mock_client_cls.return_value = mock_client

        instance = {"prompt": "Write a screenplay with dialogue", "response": sample_text}
        result = evaluate_dialogues(instance)

        assert result["score"] == 5
        assert "Dialogues detected: True" in result["explanation"]
        assert mock_client.models.generate_content.called
