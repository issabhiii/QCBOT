"""Tests for console message filtering."""

from backend.services.console_filters import should_suppress_console_message


def test_react_router_future_flag_suppressed():
    text = "⚠️ React Router Future Flag Warning: React Router will begin wrapping state updates"
    assert should_suppress_console_message(text, "warning")
    assert should_suppress_console_message(text, "error")


def test_vite_hmr_noise_suppressed():
    assert should_suppress_console_message("[vite] connecting...", "log")
    assert should_suppress_console_message("[vite] connected.", "log")


def test_react_devtools_prompt_suppressed():
    assert should_suppress_console_message("Download the React DevTools for a better development experience", "info")


def test_source_map_warning_suppressed():
    assert should_suppress_console_message("DevTools failed to load source map", "error")


def test_real_console_error_not_suppressed():
    msg = "NexusFlow analytics bootstrap failed: telemetry module unavailable"
    assert not should_suppress_console_message(msg, "error")


def test_generic_warning_suppressed():
    assert should_suppress_console_message("componentWillReceiveProps has been renamed", "warning")


def test_app_impacting_warning_kept():
    assert not should_suppress_console_message("bootstrap failed: module missing", "warning")
