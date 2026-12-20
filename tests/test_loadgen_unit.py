"""Test không cần máy chủ: thống kê, gói UDP, tham số dòng lệnh."""

from __future__ import annotations

import pytest

from loadfuzz.__main__ import build_parser
from loadfuzz.load import explain_limit, username_for
from loadfuzz.stats import percentile, save_results, summarize
from loadfuzz.udp_load import FLAG_ECHO, PACKET, ClientStats, pack, unpack


def test_percentile_nearest_rank():
    data = list(range(1, 101))  # 1..100
    assert percentile(data, 50) == 50
    assert percentile(data, 95) == 95
    assert percentile(data, 99) == 99
    assert percentile([], 50) == 0.0
    assert percentile([7], 99) == 7


def test_summarize_empty_and_values():
    assert summarize([])["count"] == 0
    s = summarize([4, 1, 3, 2])
    assert (s["min"], s["max"], s["count"]) == (1, 4, 4)
    assert s["mean"] == 2.5


def test_save_results_writes_json_and_csv(tmp_path):
    path = save_results("load", {"ok": True}, [1.5, 2.5], tmp_path)
    assert path.exists()
    assert len(list(tmp_path.glob("*_latency.csv"))) == 1


def test_udp_packet_is_24_bytes_and_roundtrips():
    raw = pack(client_id=7, seq=42, ts_us=1_700_000_000_000_000)
    assert len(raw) == PACKET.size == 24
    assert raw[:2] == b"\xb1\x6b"
    assert unpack(raw) == (0, 7, 42, 1_700_000_000_000_000)
    assert unpack(pack(1, 1, 1, flags=FLAG_ECHO))[0] == FLAG_ECHO


def test_udp_unpack_rejects_bad_packets():
    good = pack(1, 1, 1)
    assert unpack(good[:-1]) is None  # sai độ dài
    assert unpack(b"\x00\x00" + good[2:]) is None  # sai magic
    assert unpack(good[:2] + b"\x09" + good[3:]) is None  # sai version


def test_udp_stats_counts_duplicates_and_out_of_order():
    st = ClientStats()
    st.on_echo(0, 1000, 3000)
    st.on_echo(2, 1000, 3000)
    st.on_echo(1, 1000, 4000)  # đến sau seq 2 -> sai thứ tự
    st.on_echo(1, 1000, 5000)  # lần hai -> trùng
    assert len(st.seen) == 3
    assert st.out_of_order == 1
    assert st.duplicates == 1
    assert st.rtt_ms[0] == pytest.approx(2.0)


def test_username_wraps_around_seeded_accounts():
    assert username_for(0) == "load01"
    assert username_for(98) == "load99"
    assert username_for(99) == "load01"


def test_explain_limit_names_the_bottleneck():
    assert "MAX_CONNECTIONS" in explain_limit({"ERROR 503": 40})
    assert "file descriptor" in explain_limit({"OSError errno=24": 5})
    assert "PBKDF2" in explain_limit({"Timeout": 9})


def test_cli_parses_three_commands():
    p = build_parser()
    assert p.parse_args(["load", "--clients", "60"]).clients == 60
    assert p.parse_args(["ramp", "--steps", "10,20"]).steps == "10,20"
    assert p.parse_args(["udp", "--packets", "5"]).packets == 5
    with pytest.raises(SystemExit):
        p.parse_args([])
