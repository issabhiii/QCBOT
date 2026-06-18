"""Tests for instruction-driven journey engine."""

from backend.services.journey_engine import (
    build_pr_test_instructions,
    looks_like_instruction_dsl,
    parse_custom_instructions,
)


def test_looks_like_instruction_dsl():
    assert looks_like_instruction_dsl("goto https://example.com\nclick text=Shop")
    assert not looks_like_instruction_dsl("from the home page, find the business page")


def test_parse_custom_instructions_inserts_goto():
    steps = parse_custom_instructions("click text=Learn More", "https://example.com")
    assert steps[0].action == "goto"
    assert steps[0].target == "https://example.com"
    assert any(s.action == "click" for s in steps)


def test_build_pr_test_instructions():
    text = build_pr_test_instructions(
        target_url="https://example.com",
        changed_files=["src/components/DeviceCarousel.tsx"],
        matched_locators=['role=button[name="Learn More"]'],
        custom_instructions="swipe selector=.carousel direction=left",
    )
    assert "goto https://example.com" in text
    assert "Learn More" in text
    assert "swipe" in text
