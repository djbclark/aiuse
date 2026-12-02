"""``aiuse pool-of``: map a harness route (or configured seat) to its pool id."""

from __future__ import annotations

import json

import pytest

from aiuse.cli import main
from aiuse.config import validate_config
from aiuse.seat_pool import resolve_route, shared_pools


@pytest.mark.parametrize(
    ("route", "pool_id"),
    [
        ("pi/clinepass-t-e/cline-pass/some-model", "clinepass:default"),
        ("pi/clinepass/model", "clinepass:default"),
        ("claude/claude-opus-5-5", "anthropic:subscription"),
        ("claude", "anthropic:subscription"),
        ("codex/gpt-5", "openai:codex"),
        ("pi/openai-api/gpt-5", "openai:openai_api"),
        ("opencode/go/glm", "opencode:go"),
        ("opencode/zen/model", "opencode:zen"),
        ("agy/claude-sonnet-5", "google:claude_gpt"),
        ("agy/gemini-3-flash", "google:gemini"),
        ("agy/gemini-4-argon", "google:gemini"),
        ("clinepass", "clinepass:default"),
    ],
)
def test_routes_resolve_to_pool_ids(route, pool_id):
    res = resolve_route(route)
    assert res.resolved, res.reason
    assert res.pool_id == pool_id


@pytest.mark.parametrize(
    "route",
    ["", "   ", "nonesuch/model", "pi", "pi/mystery-provider/x", "agy", "agy/not-a-model"],
)
def test_unresolvable_routes_say_why(route):
    res = resolve_route(route)
    assert not res.resolved
    assert res.pool_id is None
    assert res.reason


def test_shared_pools_only_reports_collisions():
    results = [resolve_route("claude/a"), resolve_route("claude/b"), resolve_route("pi/clinepass-x/m")]
    assert shared_pools(results) == {"anthropic:subscription": ["claude/a", "claude/b"]}


def test_cli_distinct_exit_codes(capsys):
    assert main(["pool-of", "--distinct", "pi/clinepass-t-e/m", "claude/claude-opus-5-5"]) == 0
    capsys.readouterr()
    assert main(["pool-of", "--distinct", "claude/a", "claude/b"]) == 1
    assert "SHARED POOL anthropic:subscription" in capsys.readouterr().err
    assert main(["pool-of", "--distinct", "claude/a", "nonesuch/b"]) == 2
    assert "UNRESOLVED" in capsys.readouterr().out
    # An unresolvable seat outranks a collision: it is a finding, not silence.
    assert main(["pool-of", "--distinct", "claude/a", "claude/b", "nonesuch"]) == 2


def test_cli_plain_resolution_and_json(capsys):
    assert main(["pool-of", "claude/claude-opus-5-5"]) == 0
    assert capsys.readouterr().out.strip() == "claude/claude-opus-5-5 -> anthropic:subscription"
    assert main(["pool-of", "--json", "pi/clinepass-t-e/m", "claude/x"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert [r["pool_id"] for r in payload["results"]] == ["clinepass:default", "anthropic:subscription"]


def test_seats_from_config(tmp_path, capsys):
    cfg = tmp_path / "c.toml"
    cfg.write_text(
        '[seats]\nthought-thread = "pi/clinepass-t-e/m"\nkeeper = "claude/claude-opus-5-5"\nghost = "nonesuch/x"\n',
        encoding="utf-8",
    )
    base = ["pool-of", "--config", str(cfg), "--distinct"]
    assert main([*base, "--seat", "thought-thread", "--seat", "keeper"]) == 0
    assert "seat:keeper (claude/claude-opus-5-5) -> anthropic:subscription" in capsys.readouterr().out
    assert main([*base, "--seat", "keeper", "--seat", "ghost"]) == 2
    capsys.readouterr()
    assert main([*base, "--seat", "keeper", "--seat", "absent"]) == 2
    assert "no route configured" in capsys.readouterr().out


def test_usage_errors_exit_2(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["pool-of"])
    assert exc.value.code == 2
    with pytest.raises(SystemExit) as exc:
        main(["pool-of", "--distinct", "claude"])
    assert exc.value.code == 2


def test_seats_config_validation():
    assert not [i for i in validate_config({"seats": {"keeper": "claude/x"}}) if i.startswith(("error", "warning"))]
    assert any("seats.keeper" in i for i in validate_config({"seats": {"keeper": ""}}))
    assert any("seats must be" in i for i in validate_config({"seats": ["x"]}))


def test_missing_config_for_seat_is_exit_2(tmp_path, capsys):
    assert main(["pool-of", "--config", str(tmp_path / "nope.toml"), "--seat", "keeper"]) == 2
    assert "cannot load config" in capsys.readouterr().err
