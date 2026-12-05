import time

from helpers import reply, write_session

from evalharness import pi_session

TASK = {"type": "message", "message": {"role": "user", "content": [{"type": "text", "text": "Fix the bug."}]}}
SYSTEM = {"type": "message", "message": {"role": "system", "content": "", "toolsAdded": []}}


def entries_of(*items):
    return [{"type": "session", "version": 3}, SYSTEM, TASK, *items]


def test_summary_counts_tokens_and_describes_cut_off_replies():
    entries = entries_of(
        reply("length", "thinking", "toolCall", output=500),
        reply("toolUse", "toolCall"),
        reply("length", "thinking", output=16384),
    )
    s = pi_session.summarize(entries)
    assert (s.turns, s.n_input_tokens, s.n_cache_tokens, s.n_output_tokens) == (3, 300, 60, 16894)
    assert s.ended_by == "length"
    assert s.output_limit_stops == [
        "reply 1/3, 500 output tokens (thinking+toolCall); its tool calls were failed and the run continued",
        "reply 3/3, 16384 output tokens (thinking only); no tool call, so Pi ended the run here",
    ]


def test_failed_model_calls_are_counted_and_a_final_one_is_visible():
    s = pi_session.summarize(entries_of(reply("toolUse", "toolCall"), *[reply("error", error="Connection error")] * 3))
    assert s.error_replies == 3 and s.ended_by == "error" and s.last_error == "Connection error"


def test_load_reads_the_newest_session_and_skips_bad_lines(tmp_path):
    write_session(tmp_path, entries_of(reply("stop", "text")), name="a.jsonl")
    time.sleep(0.01)
    write_session(tmp_path, entries_of(reply("aborted", error="This operation was aborted")), name="b.jsonl")
    assert pi_session.summarize(pi_session.load(tmp_path)).ended_by == "aborted"
    assert pi_session.load(tmp_path / "missing") == []
