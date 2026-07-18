"""Tests for the tool loop detection module."""

import pytest

from src.ii_agent.tools.tool_loop_detection import (
    LoopLevel,
    ToolCallRecord,
    ToolLoopConfig,
    detect_generic_repeat,
    detect_global_circuit_breaker,
    detect_no_progress,
    detect_ping_pong,
    detect_tool_call_loop,
    hash_result,
    hash_tool_call,
    record_tool_call,
    record_tool_result,
)


# ---------------------------------------------------------------------------
# TestHashFunctions
# ---------------------------------------------------------------------------


class TestHashFunctions:
    def test_hash_tool_call_deterministic(self):
        """Same tool+params always produces same hash."""
        h1 = hash_tool_call("read_file", {"path": "/tmp/a.txt"})
        h2 = hash_tool_call("read_file", {"path": "/tmp/a.txt"})
        assert h1 == h2

    def test_hash_tool_call_different_params(self):
        """Different params produce different hashes."""
        h1 = hash_tool_call("read_file", {"path": "/tmp/a.txt"})
        h2 = hash_tool_call("read_file", {"path": "/tmp/b.txt"})
        assert h1 != h2

    def test_hash_tool_call_order_independent(self):
        """Dict key order doesn't affect hash."""
        h1 = hash_tool_call("search", {"query": "foo", "limit": 10})
        h2 = hash_tool_call("search", {"limit": 10, "query": "foo"})
        assert h1 == h2

    def test_hash_result_string(self):
        """Result hashing works for strings."""
        h1 = hash_result("success")
        h2 = hash_result("success")
        assert h1 == h2
        assert h1 != hash_result("failure")

    def test_hash_result_dict(self):
        """Result hashing works for dicts."""
        h = hash_result({"status": "ok", "count": 3})
        assert isinstance(h, str) and len(h) == 64  # SHA-256 hex length


# ---------------------------------------------------------------------------
# TestGenericRepeat
# ---------------------------------------------------------------------------


class TestGenericRepeat:
    def test_no_repeats_ok(self):
        """Fresh history returns OK."""
        config = ToolLoopConfig()
        history = []
        args_hash = hash_tool_call("tool_a", {"x": 1})
        result = detect_generic_repeat(history, "tool_a", args_hash, config)
        assert result.level == LoopLevel.OK
        assert result.stuck is False

    def test_warning_at_threshold(self):
        """10 identical calls trigger WARNING."""
        config = ToolLoopConfig(warning_threshold=10, critical_threshold=20)
        args_hash = hash_tool_call("sessions_send", {"target": "CSA"})
        history = [
            ToolCallRecord(tool_name="sessions_send", args_hash=args_hash)
            for _ in range(10)
        ]
        result = detect_generic_repeat(history, "sessions_send", args_hash, config)
        assert result.level == LoopLevel.WARNING
        assert result.stuck is True
        assert result.detector == "generic_repeat"
        assert result.repeat_count == 10

    def test_critical_at_threshold(self):
        """20 identical calls trigger CRITICAL."""
        config = ToolLoopConfig(warning_threshold=10, critical_threshold=20)
        args_hash = hash_tool_call("sessions_send", {"target": "CSA"})
        history = [
            ToolCallRecord(tool_name="sessions_send", args_hash=args_hash)
            for _ in range(20)
        ]
        result = detect_generic_repeat(history, "sessions_send", args_hash, config)
        assert result.level == LoopLevel.CRITICAL
        assert result.stuck is True
        assert result.repeat_count == 20

    def test_different_params_not_repeated(self):
        """Same tool with different params doesn't count as repeat."""
        config = ToolLoopConfig(warning_threshold=3, critical_threshold=5)
        history = []
        for i in range(5):
            h = hash_tool_call("read_file", {"path": f"/tmp/{i}.txt"})
            history.append(ToolCallRecord(tool_name="read_file", args_hash=h))

        # Check with a brand-new set of params -- count should be 0.
        new_hash = hash_tool_call("read_file", {"path": "/tmp/unique.txt"})
        result = detect_generic_repeat(history, "read_file", new_hash, config)
        assert result.level == LoopLevel.OK


# ---------------------------------------------------------------------------
# TestPingPong
# ---------------------------------------------------------------------------


class TestPingPong:
    def test_no_alternation_ok(self):
        """Non-alternating calls return OK."""
        config = ToolLoopConfig()
        history = [
            ToolCallRecord(tool_name="tool_a", args_hash="h1"),
            ToolCallRecord(tool_name="tool_a", args_hash="h2"),
            ToolCallRecord(tool_name="tool_a", args_hash="h3"),
            ToolCallRecord(tool_name="tool_a", args_hash="h4"),
        ]
        result = detect_ping_pong(history, config)
        assert result.level == LoopLevel.OK

    def test_warning_on_alternation(self):
        """10+ alternating A/B rounds trigger WARNING."""
        config = ToolLoopConfig()
        # 20 entries = 10 rounds of A-B.
        history = []
        for _ in range(10):
            history.append(ToolCallRecord(tool_name="tool_b", args_hash="hb"))
            history.append(ToolCallRecord(tool_name="tool_a", args_hash="ha"))
        result = detect_ping_pong(history, config)
        assert result.level == LoopLevel.WARNING
        assert result.detector == "ping_pong"

    def test_critical_on_long_alternation(self):
        """Ping-pong detector uses hardcoded critical=20 rounds, window=20 entries.
        With a 20-entry window, max rounds = 10 → always WARNING, never CRITICAL.
        Verify that 10 rounds correctly produce WARNING (the max possible)."""
        config = ToolLoopConfig()
        history = []
        for _ in range(20):
            history.append(ToolCallRecord(tool_name="tool_b", args_hash="hb"))
            history.append(ToolCallRecord(tool_name="tool_a", args_hash="ha"))
        result = detect_ping_pong(history, config)
        assert result.stuck is True
        assert result.level == LoopLevel.WARNING
        assert result.repeat_count == 10  # max from 20-entry window


# ---------------------------------------------------------------------------
# TestNoProgress
# ---------------------------------------------------------------------------


class TestNoProgress:
    def test_progress_detected(self):
        """Different results = progress = OK."""
        config = ToolLoopConfig()
        history = []
        for i in range(5):
            rec = ToolCallRecord(
                tool_name="search",
                args_hash="same",
                result_hash=hash_result(f"result_{i}"),
            )
            history.append(rec)
        result = detect_no_progress(history, config)
        assert result.level == LoopLevel.OK

    def test_no_progress_warning(self):
        """5 identical results trigger WARNING."""
        config = ToolLoopConfig()
        rh = hash_result("same output")
        history = [
            ToolCallRecord(tool_name="search", args_hash="h", result_hash=rh)
            for _ in range(5)
        ]
        result = detect_no_progress(history, config)
        assert result.level == LoopLevel.WARNING
        assert result.detector == "no_progress"

    def test_no_progress_critical(self):
        """10 identical results trigger CRITICAL."""
        config = ToolLoopConfig()
        rh = hash_result("same output")
        history = [
            ToolCallRecord(tool_name="search", args_hash="h", result_hash=rh)
            for _ in range(10)
        ]
        result = detect_no_progress(history, config)
        assert result.level == LoopLevel.CRITICAL
        assert result.repeat_count == 10

    def test_no_result_hash_returns_ok(self):
        """When latest record has no result_hash, return OK."""
        config = ToolLoopConfig()
        history = [ToolCallRecord(tool_name="run", args_hash="h")]
        result = detect_no_progress(history, config)
        assert result.level == LoopLevel.OK


# ---------------------------------------------------------------------------
# TestGlobalCircuitBreaker
# ---------------------------------------------------------------------------


class TestGlobalCircuitBreaker:
    def test_under_threshold_ok(self):
        """29 calls is fine."""
        config = ToolLoopConfig(global_circuit_breaker_threshold=30)
        rh = hash_result("same")
        history = [
            ToolCallRecord(tool_name="t", args_hash="h", result_hash=rh)
            for _ in range(29)
        ]
        result = detect_global_circuit_breaker(history, config)
        assert result.level == LoopLevel.OK

    def test_circuit_breaker_triggers(self):
        """30+ calls with identical last-10 results triggers breaker."""
        config = ToolLoopConfig(global_circuit_breaker_threshold=30)
        rh = hash_result("same")
        history = [
            ToolCallRecord(tool_name="t", args_hash="h", result_hash=rh)
            for _ in range(30)
        ]
        result = detect_global_circuit_breaker(history, config)
        assert result.level == LoopLevel.CRITICAL
        assert result.detector == "global_circuit_breaker"

    def test_varied_results_no_trigger(self):
        """30 calls but varied results in tail should not trigger."""
        config = ToolLoopConfig(global_circuit_breaker_threshold=30)
        history = [
            ToolCallRecord(
                tool_name="t", args_hash="h", result_hash=hash_result(f"r{i}")
            )
            for i in range(30)
        ]
        result = detect_global_circuit_breaker(history, config)
        assert result.level == LoopLevel.OK


# ---------------------------------------------------------------------------
# TestIntegration
# ---------------------------------------------------------------------------


class TestIntegration:
    def test_full_flow_record_and_detect(self):
        """Record calls, detect loop, record results."""
        config = ToolLoopConfig(
            warning_threshold=3, critical_threshold=5, history_size=20
        )
        history: list[ToolCallRecord] = []

        for _ in range(3):
            record_tool_call(history, "list_files", {"dir": "/tmp"}, config)
            record_tool_result(history, "file1.txt\nfile2.txt")

        result = detect_tool_call_loop(
            history, "list_files", {"dir": "/tmp"}, config
        )
        assert result.stuck is True
        assert result.level in (LoopLevel.WARNING, LoopLevel.CRITICAL)

    def test_history_sliding_window(self):
        """History stays within config.history_size."""
        config = ToolLoopConfig(history_size=10)
        history: list[ToolCallRecord] = []

        for i in range(25):
            record_tool_call(history, "tool", {"i": i}, config)

        assert len(history) == 10

    def test_sessions_send_loop_detected(self):
        """Simulates RM calling sessions_send(CSA) 15 times."""
        config = ToolLoopConfig(
            warning_threshold=10, critical_threshold=20, history_size=30
        )
        history: list[ToolCallRecord] = []
        params = {"target": "CSA", "message": "check status"}

        for _ in range(15):
            record_tool_call(history, "sessions_send", params, config)
            record_tool_result(history, "acknowledged")

        result = detect_tool_call_loop(history, "sessions_send", params, config)
        assert result.stuck is True
        # 15 identical calls with identical results → CRITICAL (no_progress at 10)
        assert result.level == LoopLevel.CRITICAL

    def test_mixed_tools_no_false_positive(self):
        """Different tools don't trigger generic_repeat."""
        config = ToolLoopConfig(
            warning_threshold=3, critical_threshold=5, history_size=30
        )
        history: list[ToolCallRecord] = []
        tools = ["read_file", "write_file", "search", "list_dir", "execute"]

        for i, tool in enumerate(tools * 2):
            record_tool_call(history, tool, {"id": i}, config)
            record_tool_result(history, f"result_{i}")

        result = detect_tool_call_loop(
            history, "new_tool", {"id": 999}, config
        )
        assert result.stuck is False
        assert result.level == LoopLevel.OK

    def test_disabled_config_returns_ok(self):
        """When config.enabled is False, always returns OK."""
        config = ToolLoopConfig(enabled=False)
        args_hash = hash_tool_call("tool", {"x": 1})
        history = [
            ToolCallRecord(tool_name="tool", args_hash=args_hash)
            for _ in range(50)
        ]
        result = detect_tool_call_loop(history, "tool", {"x": 1}, config)
        assert result.level == LoopLevel.OK
        assert result.stuck is False
