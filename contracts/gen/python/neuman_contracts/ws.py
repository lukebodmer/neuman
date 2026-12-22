"""Generated from schemas/ws.schema.json by contracts/codegen — do not edit."""

import json

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from ._registry import RESOURCES

SCHEMA = json.loads(r"""
{
 "$defs": {
  "approval": {
   "additionalProperties": false,
   "description": "Inbound: a verdict on one pending tool call (D12). A verdict that never arrives times out as a denial \u2014 a disconnected client must never become a grant.",
   "properties": {
    "approved": {
     "type": "boolean"
    },
    "reason": {
     "maxLength": 1024,
     "type": "string"
    },
    "tool_call_id": {
     "$ref": "#/$defs/toolCallId"
    },
    "type": {
     "const": "approval"
    }
   },
   "required": [
    "type",
    "tool_call_id",
    "approved"
   ],
   "type": "object"
  },
  "compacted": {
   "additionalProperties": false,
   "description": "Outbound: the oldest span of the conversation was replaced by a summary, so the capacity bar is about to fall by most of its width and the agent has lost detail it may be asked about. Advisory, like `truncated` \u2014 a client that ignores it is correct, just less informative. It exists because an unexplained drop reads as a defect: while an earlier version edited history without recording the edit the reported prompt size alternated between two histories and nothing on screen accounted for either (N119, N120). Compaction is the only move that changes what the next step projects, so it is the only thing that moves the bar downward, and the only one that needs to say so.",
   "properties": {
    "seq": {
     "description": "The row in this branch's log that this frame accompanies. A reader that joins the branch draws its projection through this row and applies the frames after it, so a boundary frame without one would leave the cut behind its own content (D113).",
     "minimum": 1,
     "type": "integer"
    },
    "summarized_messages": {
     "description": "How many messages the summary replaced. Zero is legitimate: a history short enough to need no summary produces no action at all, so a frame carrying zero means the span was empty rather than that nothing happened.",
     "minimum": 0,
     "type": "integer"
    },
    "type": {
     "const": "compacted"
    }
   },
   "required": [
    "type",
    "seq"
   ],
   "type": "object"
  },
  "done": {
   "additionalProperties": false,
   "description": "Outbound: the turn ended, for the stated reason. Exactly one done frame per turn; the client may send a new message after it. `seq` is the `turn_complete` event, the boundary a fork resolves `after` to.",
   "properties": {
    "reason": {
     "enum": [
      "stop",
      "max_iterations",
      "budget_exhausted",
      "interrupted",
      "model_error",
      "reasoning_error"
     ]
    },
    "seq": {
     "minimum": 1,
     "type": "integer"
    },
    "type": {
     "const": "done"
    }
   },
   "required": [
    "type",
    "reason",
    "seq"
   ],
   "type": "object"
  },
  "error": {
   "additionalProperties": false,
   "description": "Outbound: something went wrong. A turn-ending error is always followed by a done frame carrying the matching reason.",
   "properties": {
    "code": {
     "enum": [
      "unknown_message",
      "turn_in_flight",
      "invalid_request",
      "budget_exhausted",
      "model_error",
      "reasoning_error"
     ]
    },
    "message": {
     "type": "string"
    },
    "type": {
     "const": "error"
    }
   },
   "required": [
    "type",
    "code"
   ],
   "type": "object"
  },
  "interrupt": {
   "additionalProperties": false,
   "description": "Inbound: stop now. Cancels any in-flight dispatch (the runner kills the cgroup, not the process group) and denies every pending approval.",
   "properties": {
    "type": {
     "const": "interrupt"
    }
   },
   "required": [
    "type"
   ],
   "type": "object"
  },
  "message": {
   "additionalProperties": false,
   "description": "Inbound: start a turn. Rejected with error code turn_in_flight when one is already running \u2014 a second concurrent turn would race on the event log's sequence and on the token budget.",
   "properties": {
    "content": {
     "minLength": 1,
     "type": "string"
    },
    "model": {
     "description": "A model catalog name; the core admits it only if the user's composed policy grants it.",
     "minLength": 1,
     "type": "string"
    },
    "reasoning": {
     "description": "How hard the model should think on this turn, as one of the levels its catalog entry declares. Per-turn and chosen by the user, like `auto_accept` and unlike the window or the costs -- the same question asked twice in one session can deserve different answers.\n\nOmitted means the model's declared default. A level the model does not declare is refused by name rather than forwarded: a provider's own error for an unknown effort string arrives mid-turn, after the tokens are spent.",
     "minLength": 1,
     "type": "string"
    },
    "type": {
     "const": "message"
    },
    "workspace_context": {
     "description": "Optional snapshot of an extension workspace's local data, supplied by the client for this turn (D168). Honored only on a session anchored to a workspace; the core wraps it as untrusted data in the prompt. Bounded like every inbound string that reaches a model request.",
     "maxLength": 32768,
     "type": "string"
    }
   },
   "required": [
    "type",
    "content",
    "model"
   ],
   "type": "object"
  },
  "reasoning": {
   "additionalProperties": false,
   "description": "Outbound: streamed reasoning content, when the model produces it.",
   "properties": {
    "text": {
     "type": "string"
    },
    "type": {
     "const": "reasoning"
    }
   },
   "required": [
    "type",
    "text"
   ],
   "type": "object"
  },
  "resume": {
   "additionalProperties": false,
   "description": "Outbound, and first on every socket that asked where to resume from (`?after=`): the branch's in-flight step, so a window that opened a session mid-turn draws the history from its own projection and the live step from here without drawing either twice. A socket that does not ask never receives one, which is what keeps this additive rather than a change to what 0.1.0 clients see (D113).\n\n`state` says whether a turn is running, and whether it is blocked on a person \u2014 the one fact a reader needs in order to open in the right state before the first frame arrives. An empty `frames` on a running turn is ordinary: the step is waiting on the model, or on a person.\n\n`from_seq` is the cut. The client draws its projection only through that row \u2014 with `GET /api/sessions/{id}` answering the same number as `resume_seq`, taken from the same feed \u2014 and then applies `frames`, which begin after it. The buffer holds one step: a boundary frame (`user_message`, `tool_proposal`, `tool_result`, `compacted`, `done`) writes a row the projection reproduces, so it clears the buffer and moves `from_seq` to itself.",
   "properties": {
    "complete": {
     "description": "False when the buffer overflowed its cap, so `frames` starts part-way into the reply rather than at its first token. The reader is told rather than shown a fragment as though it were the whole.",
     "type": "boolean"
    },
    "frames": {
     "description": "The frames emitted since `from_seq`, oldest first. The same shapes a live socket receives, which is what lets one renderer draw both.",
     "items": {
      "$ref": "#"
     },
     "type": "array"
    },
    "from_seq": {
     "description": "The last row in this branch's log that the projection accounts for. Zero is a branch with no rows.",
     "minimum": 0,
     "type": "integer"
    },
    "state": {
     "description": "The coarse state the rail draws. `approval` means the turn is blocked on a person and `GET /api/branches/{id}/pending` has the card; it is reported here so a window opening mid-wait does not have to wait for the working-set poll to learn it.",
     "enum": [
      "idle",
      "running",
      "approval"
     ]
    },
    "type": {
     "const": "resume"
    }
   },
   "required": [
    "type",
    "from_seq",
    "state",
    "complete",
    "frames"
   ],
   "type": "object"
  },
  "steer": {
   "additionalProperties": false,
   "description": "Inbound: extra user input folded into the conversation at the next safe point, without ending the turn. The safe point is the step boundary: after the tool calls of the answer being written, before the next request is built. A message that arrives after the turn's last step is folded into the log before `done` where the turn can still do it; a message the core accepted is never dropped.",
   "properties": {
    "client_id": {
     "description": "A client-minted id for this message, echoed on the `user_message` frame it becomes. It lets the window that queued the row attach the echo to it exactly, instead of matching on content; the core treats it as opaque, does not log it, and never shows it to the model. Omitted by a client that has no pending row to reconcile, in which case the echo carries none and a window matches on content.",
     "maxLength": 64,
     "minLength": 1,
     "type": "string"
    },
    "content": {
     "minLength": 1,
     "type": "string"
    },
    "type": {
     "const": "steer"
    }
   },
   "required": [
    "type",
    "content"
   ],
   "type": "object"
  },
  "token": {
   "additionalProperties": false,
   "description": "Outbound: one streamed piece of assistant content.",
   "properties": {
    "text": {
     "type": "string"
    },
    "type": {
     "const": "token"
    }
   },
   "required": [
    "type",
    "text"
   ],
   "type": "object"
  },
  "toolApproval": {
   "additionalProperties": false,
   "description": "Outbound: a human is being asked about this proposal, and the harness is now blocked waiting for a verdict. Separate from `tool_proposal`, which is emitted before the gate runs and therefore cannot know \u2014 and separate from `tool_decision`, which reports the answer. A client shows its approve/deny controls on this frame and removes them on the decision; showing them on the proposal meant they appeared for calls nobody was asked about, and under `yolo` they never went away (N89).",
   "properties": {
    "preview": {
     "$ref": "#/$defs/writePreview"
    },
    "tool_call_id": {
     "$ref": "#/$defs/toolCallId"
    },
    "type": {
     "const": "tool_approval_required"
    }
   },
   "required": [
    "type",
    "tool_call_id"
   ],
   "type": "object"
  },
  "toolCallId": {
   "description": "The model-assigned tool call id, or a server-generated hex id when the model omitted one. Correlates proposal \u2192 decision \u2192 result.",
   "maxLength": 128,
   "minLength": 1,
   "type": "string"
  },
  "toolDecision": {
   "additionalProperties": false,
   "description": "Outbound: the verdict on a proposal. consent=true means a human was asked; false means the gate decided alone.",
   "properties": {
    "accepted": {
     "type": "boolean"
    },
    "consent": {
     "type": "boolean"
    },
    "tool_call_id": {
     "$ref": "#/$defs/toolCallId"
    },
    "type": {
     "const": "tool_decision"
    }
   },
   "required": [
    "type",
    "tool_call_id",
    "accepted",
    "consent"
   ],
   "type": "object"
  },
  "toolProposal": {
   "additionalProperties": false,
   "description": "Outbound: the model proposed a tool call. Emitted before the capability gate runs, so a proposal is not a decision and must never be rendered as one.",
   "properties": {
    "arguments": {
     "type": "object"
    },
    "name": {
     "type": "string"
    },
    "seq": {
     "description": "The row in this branch's log that this frame accompanies. A reader that joins the branch draws its projection through this row and applies the frames after it, so a boundary frame without one would leave the cut behind its own content (D113).",
     "minimum": 1,
     "type": "integer"
    },
    "tool_call_id": {
     "$ref": "#/$defs/toolCallId"
    },
    "type": {
     "const": "tool_proposal"
    }
   },
   "required": [
    "type",
    "tool_call_id",
    "name",
    "arguments",
    "seq"
   ],
   "type": "object"
  },
  "toolResult": {
   "additionalProperties": false,
   "description": "Outbound: what running one tool produced. content is untrusted output wrapped in the harness's delimiters and must be rendered as data, never interpreted as markup or instructions (D23).",
   "properties": {
    "cancelled": {
     "type": "boolean"
    },
    "canvas": {
     "additionalProperties": false,
     "description": "The result is the branch's canvas, at this revision. The HTML is not in this frame; the client fetches it from /api/branches/{id}/tools/{call_id}/canvas-source. One canvas per branch: revision orders the results, and a fork inherits the history.",
     "properties": {
      "assets": {
       "items": {
        "additionalProperties": false,
        "properties": {
         "media_type": {
          "type": "string"
         },
         "name": {
          "type": "string"
         },
         "path": {
          "type": "string"
         }
        },
        "required": [
         "name",
         "path",
         "media_type"
        ],
        "type": "object"
       },
       "maxItems": 8,
       "type": "array"
      },
      "bytes": {
       "minimum": 0,
       "type": "integer"
      },
      "interactive": {
       "type": "boolean"
      },
      "present": {
       "type": "boolean"
      },
      "revision": {
       "minimum": 1,
       "type": "integer"
      },
      "title": {
       "type": "string"
      }
     },
     "required": [
      "revision",
      "title",
      "interactive",
      "present"
     ],
     "type": "object"
    },
    "content": {
     "type": "string"
    },
    "exit_code": {
     "description": "The tool's exit status, or -1 when it never ran (denied, malformed arguments, or an unreachable runner).",
     "type": "integer"
    },
    "has_image": {
     "description": "The result carries a picture (fs_image), which is not in this frame. Present rather than sending megabytes of base64 over the socket: the client fetches the bytes from /api/branches/{id}/tools/{call_id}/image. Absent when there is no image.",
     "type": "boolean"
    },
    "name": {
     "type": "string"
    },
    "persisted": {
     "additionalProperties": false,
     "description": "Paths in the dispatch scratch holding output too large for the preview, keyed by stream. The client titles a later fs_read/fs_search of such a path with the call that produced it; the model is handed the same path in a note. Absent when nothing was persisted.",
     "properties": {
      "stderr": {
       "type": "string"
      },
      "stdout": {
       "type": "string"
      }
     },
     "type": "object"
    },
    "seq": {
     "description": "The row in this branch's log that this frame accompanies. A reader that joins the branch draws its projection through this row and applies the frames after it, so a boundary frame without one would leave the cut behind its own content (D113).",
     "minimum": 1,
     "type": "integer"
    },
    "structured": {
     "description": "Structured output from a runner-native operation (e.g. a trash destination).",
     "type": [
      "object",
      "null"
     ]
    },
    "timed_out": {
     "type": "boolean"
    },
    "tool_call_id": {
     "$ref": "#/$defs/toolCallId"
    },
    "type": {
     "const": "tool_result"
    },
    "wall_ms": {
     "minimum": 0,
     "type": "integer"
    }
   },
   "required": [
    "type",
    "tool_call_id",
    "name",
    "content",
    "exit_code",
    "wall_ms",
    "timed_out",
    "cancelled",
    "seq"
   ],
   "type": "object"
  },
  "truncated": {
   "additionalProperties": false,
   "description": "Outbound: the reply hit the token cap mid-thought and the turn is continuing from it. Advisory, like `waiting` \u2014 a client that ignores it is correct, just less informative. It exists because the alternative looked identical to a finished answer: `finish_reason: \"length\"` was recorded in the event log and read by nothing, so a generation cut off at 4096 tokens ended the turn as a clean stop and the user saw reasoning followed by silence (N90).",
   "properties": {
    "step": {
     "description": "Which step of the turn was cut off.",
     "minimum": 1,
     "type": "integer"
    },
    "type": {
     "const": "truncated"
    }
   },
   "required": [
    "type",
    "step"
   ],
   "type": "object"
  },
  "usage": {
   "additionalProperties": false,
   "description": "Outbound: token accounting for one model call, as the gateway reported it, with the window those tokens were spent against.",
   "properties": {
    "compacts_above": {
     "description": "The history size, in tokens, above which this turn will summarize the oldest span and continue. This is what a capacity bar should measure against, not `context_tokens`: the window reserves room for the reply, a margin and the compaction reserve before the conversation gets any, so on a 65,536-token model compaction fires at 30,311 and a bar against the window sat a little under half full at the moment it happened \u2014 which reads as a defect rather than as the designed behaviour. `context_tokens` remains the fact models are compared on and belongs in the detail; this is the number being approached. Absent when the window is unknown, like `context_tokens`.",
     "minimum": 1,
     "type": "integer"
    },
    "context_tokens": {
     "description": "The resolved model's context window, when the operator recorded one. Present so a client can show how full the context is: a token count without a denominator cannot be read, since 12,000 is comfortable on one model and fatal on another. Absent rather than zero when unknown, so a client draws nothing instead of a bar against a guessed ceiling \u2014 budgeting against an unrecorded window is what ended two sessions (N86).",
     "minimum": 1,
     "type": "integer"
    },
    "cost_today": {
     "additionalProperties": false,
     "description": "What this branch has spent today (since 00:00 UTC), summed from the rows it wrote itself: a fork inherits its source's transcript but not its bill, so a copied prefix contributes nothing. Sent with every step so the figure survives a reload and needs no counter in memory; it is the branch's day, not the conversation's life and not the session's. Absent when no step today could be priced \u2014 a local model, whose spend is unknown rather than zero, so the client shows no figure instead of $0.00. `estimated` means some part came from declared rates rather than a provider's own charge. `unpriced` counts the steps today that could not be priced, in which case `usd` is a floor and the client marks it as one. Compaction's own model calls are included, recorded on the row that spent them.",
     "properties": {
      "estimated": {
       "type": "boolean"
      },
      "unpriced": {
       "minimum": 0,
       "type": "integer"
      },
      "usd": {
       "minimum": 0,
       "type": "number"
      }
     },
     "required": [
      "usd"
     ],
     "type": "object"
    },
    "history_tokens": {
     "description": "The history size of the last request, in the same units as `compacts_above`: the provider's `prompt_tokens` less the system prompt and tool schemas, which are request overhead rather than conversation. This is the numerator a capacity bar should use; `usage.prompt_tokens` remains in the detail because it is what the provider billed. Absent from an older server or a response recorded before this field existed.",
     "minimum": 0,
     "type": "integer"
    },
    "type": {
     "const": "usage"
    },
    "usage": {
     "properties": {
      "completion_tokens": {
       "description": "Output tokens for this request, including any reasoning tokens the provider reports inside the completion count.",
       "minimum": 0,
       "type": "integer"
      },
      "completion_tokens_details": {
       "description": "Provider-reported breakdown of the output. `reasoning_tokens` is a subset of `completion_tokens` where the provider reports it.",
       "properties": {
        "reasoning_tokens": {
         "minimum": 0,
         "type": "integer"
        }
       },
       "type": "object"
      },
      "cost": {
       "description": "A provider-computed charge for this request, when the endpoint reports one (OpenRouter does). It already reflects that provider's cache pricing and is believed over a rate table.",
       "minimum": 0,
       "type": "number"
      },
      "prompt_tokens": {
       "description": "Input tokens for this request, including tokens that hit a provider cache.",
       "minimum": 0,
       "type": "integer"
      },
      "prompt_tokens_details": {
       "description": "Provider-reported breakdown of the input. `cached_tokens` is a subset of `prompt_tokens`, not an additional count; it is present when the endpoint reports a cache hit.",
       "properties": {
        "cached_tokens": {
         "minimum": 0,
         "type": "integer"
        }
       },
       "type": "object"
      },
      "total_tokens": {
       "minimum": 0,
       "type": "integer"
      }
     },
     "type": "object"
    }
   },
   "required": [
    "type",
    "usage"
   ],
   "type": "object"
  },
  "userMessage": {
   "additionalProperties": false,
   "description": "Outbound: the turn's opening input, or a steering message, echoed as it entered the log. `seq` is its position in the branch's log; the opening message's seq is the `at_seq` a fork resolves `before` to retry it.",
   "properties": {
    "client_id": {
     "description": "Present only when this row is a steering message whose sender supplied one, so that sender's window can remove the queued row it drew before the core had the row. Opaque and not a fact about the conversation: a client that queued no row ignores it, and a core that receives none leaves it off, in which case the window matches the echo on content.",
     "maxLength": 64,
     "minLength": 1,
     "type": "string"
    },
    "content": {
     "type": "string"
    },
    "seq": {
     "minimum": 1,
     "type": "integer"
    },
    "type": {
     "const": "user_message"
    }
   },
   "required": [
    "type",
    "content",
    "seq"
   ],
   "type": "object"
  },
  "waiting": {
   "additionalProperties": false,
   "description": "Outbound: the turn has started and is waiting on something slow before any token can arrive. Advisory \u2014 a client that ignores it is correct, just less informative. Sent at most once per wait, never as a heartbeat.\n\nIt exists because a locally-hosted model may need to be loaded into VRAM on first use, which takes tens of seconds. Without a frame saying so the client shows nothing between send and the first token, which is indistinguishable from a hung appliance.",
   "properties": {
    "detail": {
     "description": "Human-readable, for display. Never parsed.",
     "maxLength": 200,
     "type": "string"
    },
    "on": {
     "description": "What is being waited on. `model` means the endpoint is reachable but not yet ready to generate \u2014 typically loading weights.",
     "enum": [
      "model"
     ]
    },
    "type": {
     "const": "waiting"
    }
   },
   "required": [
    "type",
    "on"
   ],
   "type": "object"
  },
  "writePreview": {
   "additionalProperties": false,
   "description": "What a mutating write would do, resolved by the tool itself before any verdict exists. Present on `tool_approval_required` for fs_write and fs_edit, and on a `tool_result`'s `structured` once the write has happened. Absent when the preview dispatch failed, which is not an error: an approval must still be askable when the diff is not, and a client without one falls back to rendering the call's arguments. Computed by the same code that performs the write, so it describes that write rather than offering a second opinion about it.",
   "properties": {
    "created": {
     "description": "True when the file does not exist yet, so there is nothing to diff against.",
     "type": "boolean"
    },
    "diff": {
     "description": "Unified diff, truncated for display; the whole patch is in the event log.",
     "type": "string"
    },
    "new_bytes": {
     "minimum": 0,
     "type": "integer"
    },
    "old_bytes": {
     "minimum": 0,
     "type": "integer"
    },
    "path": {
     "description": "Absolute path, as the tool resolved it.",
     "type": "string"
    },
    "rows": {
     "description": "The same diff as numbered rows, so a client renders line numbers without reimplementing the walk through hunk headers that carry them. Each row is {kind, old, new, text} where kind is context|add|remove|hunk and old/new are line numbers, null on the side where the line does not exist. The `diff` string stays authoritative: rows are for looking at, a patch is for applying.",
     "items": {
      "additionalProperties": false,
      "properties": {
       "kind": {
        "enum": [
         "context",
         "add",
         "remove",
         "hunk"
        ]
       },
       "new": {
        "minimum": 1,
        "type": [
         "integer",
         "null"
        ]
       },
       "old": {
        "minimum": 1,
        "type": [
         "integer",
         "null"
        ]
       },
       "text": {
        "type": "string"
       }
      },
      "required": [
       "kind",
       "old",
       "new",
       "text"
      ],
      "type": "object"
     },
     "type": "array"
    }
   },
   "required": [
    "path",
    "diff",
    "created",
    "old_bytes",
    "new_bytes"
   ],
   "type": "object"
  }
 },
 "$schema": "https://json-schema.org/draft/2020-12/schema",
 "description": "The WebSocket message vocabulary between the chat UI and the decision core, on /ws/branches/{branch_id}. A socket is one branch of a session: the branch is the transcript a turn appends to, and two branches of one session may have turns running at once. Authored once the harness inbox (D12) and the client surface existed \u2014 designing it earlier would have been guessing. The socket is authenticated on the upgrade by the session cookie, and Origin is checked explicitly because browsers do not apply CORS to WebSockets; this schema describes message shape only and confers no authority. Inbound messages come from the untrusted network surface (D1) and must be validated before they reach an inbox. Outbound messages are a projection of the branch's event log, never a second source of truth: the log is authoritative and a client that missed a frame re-reads the branch's session rather than reconstructing from the stream.",
 "oneOf": [
  {
   "$ref": "#/$defs/message"
  },
  {
   "$ref": "#/$defs/approval"
  },
  {
   "$ref": "#/$defs/steer"
  },
  {
   "$ref": "#/$defs/interrupt"
  },
  {
   "$ref": "#/$defs/userMessage"
  },
  {
   "$ref": "#/$defs/token"
  },
  {
   "$ref": "#/$defs/reasoning"
  },
  {
   "$ref": "#/$defs/toolProposal"
  },
  {
   "$ref": "#/$defs/toolApproval"
  },
  {
   "$ref": "#/$defs/toolDecision"
  },
  {
   "$ref": "#/$defs/toolResult"
  },
  {
   "$ref": "#/$defs/usage"
  },
  {
   "$ref": "#/$defs/truncated"
  },
  {
   "$ref": "#/$defs/compacted"
  },
  {
   "$ref": "#/$defs/error"
  },
  {
   "$ref": "#/$defs/done"
  },
  {
   "$ref": "#/$defs/waiting"
  },
  {
   "$ref": "#/$defs/resume"
  }
 ],
 "properties": {
  "type": {
   "enum": [
    "message",
    "approval",
    "steer",
    "interrupt",
    "user_message",
    "token",
    "reasoning",
    "tool_proposal",
    "tool_approval_required",
    "tool_decision",
    "tool_result",
    "usage",
    "truncated",
    "compacted",
    "error",
    "done",
    "waiting",
    "resume"
   ]
  }
 },
 "required": [
  "type"
 ],
 "title": "ws",
 "type": "object"
}
""")


def _build() -> Draft202012Validator:
    registry: Registry = Registry()
    for name, contents in RESOURCES.items():
        registry = registry.with_resource(name, Resource.from_contents(contents))
    return Draft202012Validator(SCHEMA, registry=registry)


_VALIDATOR = _build()


def validate(instance: object) -> None:
    """Raise jsonschema.ValidationError unless instance satisfies the schema."""
    _VALIDATOR.validate(instance)


def is_valid(instance: object) -> bool:
    """Return True when instance satisfies the schema."""
    return _VALIDATOR.is_valid(instance)
