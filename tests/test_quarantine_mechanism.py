"""Test to verify the quarantine mechanism is working correctly."""

import pytest


@pytest.mark.quarantined(
    owner="test-engineer",
    reason="Test quarantined for verification",
    review_date="2026-12-08",
)
def test_quarantine_registration():
    """Test that quarantine marker is properly registered."""
    marks = {mark.name: mark for mark in test_quarantine_registration.pytestmark}
    assert "quarantined" in marks
    assert marks["quarantined"].kwargs["owner"] == "test-engineer"
    assert marks["quarantined"].kwargs["reason"] == "Test quarantined for verification"


@pytest.mark.flaky(reruns=2, reruns_delay=1)
def test_flaky_marker_direct():
    """Test that direct flaky marker still works."""
    marks = {mark.name: mark for mark in test_flaky_marker_direct.pytestmark}
    assert "flaky" in marks
    assert marks["flaky"].kwargs == {"reruns": 2, "reruns_delay": 1}


def test_normal_test():
    """Test that normal tests work without markers."""
    marks = [mark.name for mark in getattr(test_normal_test, "pytestmark", [])]
    assert "quarantined" not in marks
    assert "flaky" not in marks
