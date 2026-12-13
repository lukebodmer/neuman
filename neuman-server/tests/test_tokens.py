"""Canonical token accounting across the provider dialects Neuman speaks.

The same three numbers arrive as OpenAI's `prompt_tokens` / `completion_tokens`
/ `total_tokens`, and the cache split arrives either as
`prompt_tokens_details.cached_tokens` or as DeepSeek's
`prompt_cache_hit_tokens` / `prompt_cache_miss_tokens`. The harness stores the
provider dict and adds one canonical shape; these tests pin that shape rather
than any one provider's spelling.
"""

from neuman_server.decision.harness.tokens import (
    cached_input_tokens,
    input_tokens,
    normalise_usage,
    output_tokens,
    reasoning_tokens,
    total_tokens,
)


def test_openai_style_usage_is_left_alone_and_totalled():
    usage = {
        "prompt_tokens": 1000,
        "completion_tokens": 50,
        "total_tokens": 1050,
        "prompt_tokens_details": {"cached_tokens": 900},
    }

    normalised = normalise_usage(usage)

    assert normalised["prompt_tokens"] == 1000
    assert normalised["completion_tokens"] == 50
    assert normalised["total_tokens"] == 1050
    assert normalised["prompt_tokens_details"]["cached_tokens"] == 900


def test_deepseek_cache_hit_is_the_same_figure_as_cached_tokens():
    """DeepSeek's pair is a subset of the prompt, not an extra count.

    Billing and the context bar both need the cached part; the raw keys stay in
    the dict so an audit read still sees what the provider actually said.
    """

    usage = {
        "prompt_tokens": 1000,
        "completion_tokens": 50,
        "prompt_cache_hit_tokens": 600,
        "prompt_cache_miss_tokens": 400,
    }

    normalised = normalise_usage(usage)

    assert input_tokens(normalised) == 1000
    assert cached_input_tokens(normalised) == 600
    assert normalised["prompt_tokens_details"]["cached_tokens"] == 600
    assert normalised["total_tokens"] == 1050
    # The provider's own names are preserved for the audit copy.
    assert normalised["prompt_cache_hit_tokens"] == 600
    assert normalised["prompt_cache_miss_tokens"] == 400


def test_responses_style_input_details_are_the_same_cache_figure():
    """OpenAI's Responses API names the pair `input_tokens` / `output_tokens`.

    The chat-completions route uses `prompt_tokens` / `completion_tokens`, but
    the same appliance may be pointed at an endpoint that speaks the newer
    shape. The cache subset moved with it.
    """

    usage = {
        "input_tokens": 1000,
        "output_tokens": 50,
        "input_tokens_details": {"cached_tokens": 750},
        "output_tokens_details": {"reasoning_tokens": 20},
    }

    normalised = normalise_usage(usage)

    assert normalised["prompt_tokens"] == 1000
    assert normalised["completion_tokens"] == 50
    assert normalised["total_tokens"] == 1050
    assert normalised["prompt_tokens_details"]["cached_tokens"] == 750
    assert normalised["completion_tokens_details"]["reasoning_tokens"] == 20


def test_a_local_model_with_no_cache_still_gets_a_total():
    usage = {"prompt_tokens": 12, "completion_tokens": 3}

    normalised = normalise_usage(usage)

    assert normalised["total_tokens"] == 15
    assert "prompt_tokens_details" not in normalised


def test_reasoning_is_a_subset_of_the_completion_count():
    usage = {
        "prompt_tokens": 100,
        "completion_tokens": 80,
        "completion_tokens_details": {"reasoning_tokens": 30},
    }

    normalised = normalise_usage(usage)

    assert output_tokens(normalised) == 80
    assert reasoning_tokens(normalised) == 30
    assert normalised["total_tokens"] == 180


def test_strings_floats_and_impossible_counts_do_not_raise():
    """Usage is stored after the tokens are spent; a cast must not fail later."""

    usage = {
        "prompt_tokens": "1000",
        "completion_tokens": 12.0,
        "total_tokens": "1012",
        "prompt_tokens_details": {"cached_tokens": "2000"},
    }

    normalised = normalise_usage(usage)

    assert normalised["prompt_tokens"] == 1000
    assert normalised["completion_tokens"] == 12
    assert normalised["total_tokens"] == 1012
    # Cached is a subset, so it cannot exceed the prompt.
    assert normalised["prompt_tokens_details"]["cached_tokens"] == 1000


def test_a_missing_usage_is_empty_not_a_zero_record():
    assert normalise_usage(None) == {}
    assert total_tokens({}) == 0
