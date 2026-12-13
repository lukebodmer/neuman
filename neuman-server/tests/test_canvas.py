"""The canvas is model-authored HTML in the log; these pin its small rules."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from neuman_server.decision.ops import canvas


def _proposal(call_id: str, args: dict) -> SimpleNamespace:
    return SimpleNamespace(
        kind="tool_proposal",
        payload={"tool_call_id": call_id, "name": "canvas", "arguments": args},
    )


def _result(call_id: str, meta: dict) -> SimpleNamespace:
    return SimpleNamespace(
        kind="tool_result",
        payload={
            "tool_call_id": call_id,
            "name": "canvas",
            "exit_code": 0,
            "canvas": meta,
        },
    )


def test_show_counts_revisions_and_names_the_assets():
    html = "<!doctype html><p>hello</p>"
    outcome = canvas.show(
        {
            "action": "show",
            "title": "Trip planner",
            "html": html,
            "assets": [{"name": "route", "path": "route.gif"}],
        },
        [],
    )

    assert outcome.canvas is not None
    assert outcome.canvas["revision"] == 1
    assert outcome.canvas["assets"] == [
        {"name": "route", "path": "route.gif", "media_type": "image/gif"}
    ]
    assert "revision 1, static" in outcome.content
    assert "Scripts are disabled" in outcome.content

    events = [
        _proposal("c1", {"action": "show", "html": html, "title": "Trip planner"}),
        _result("c1", outcome.canvas),
    ]
    second = canvas.show({**outcome.canvas, "html": html, "title": "Trip planner"}, events)
    assert second.canvas is not None
    assert second.canvas["revision"] == 2


def test_read_returns_the_latest_source_not_the_metadata():
    first = {"revision": 1, "title": "One", "interactive": False, "assets": []}
    second = {"revision": 2, "title": "Two", "interactive": True, "assets": []}
    events = [
        _proposal("c1", {"action": "show", "html": "<p>one</p>"}),
        _result("c1", first),
        _proposal("c2", {"action": "show", "html": "<p>two</p>"}),
        _result("c2", second),
    ]

    outcome = canvas.show({"action": "read"}, events)

    assert "<p>two</p>" in outcome.content
    assert "revision 2, interactive" in outcome.content
    assert outcome.canvas is None


def test_source_for_returns_the_raw_document_and_refuses_an_unrun_call():
    meta = {
        "revision": 3,
        "title": "Chart",
        "interactive": True,
        "assets": [],
        "present": True,
    }
    events = [
        _proposal("c1", {"action": "show", "html": "<svg></svg>"}),
        _result("c1", meta),
    ]
    source = canvas.source_for(events, "c1")
    assert source is not None
    assert source["html"] == "<svg></svg>"
    assert source["revision"] == 3
    assert canvas.source_for(events, "missing") is None
    assert canvas.source_for([_proposal("c9", {"html": "<p>x</p>"})], "c9") is None


@pytest.mark.parametrize(
    "args",
    [
        {"action": "show", "html": "<p>x</p>" * 9000},
        {"action": "show", "html": "<p>x</p>", "assets": [{"name": "run", "path": "x.js"}]},
        {"action": "show", "html": "<p>x</p>", "assets": [{"name": "a/b", "path": "x.png"}]},
        {"action": "show", "html": "<p>x</p>", "interactive": "yes"},
        {"action": "nope"},
    ],
)
def test_show_refuses_what_it_cannot_serve(args):
    with pytest.raises(canvas.CanvasError):
        canvas.show(args, [])
