"""Generated from schemas/extension.schema.json by contracts/codegen — do not edit."""

import json

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from ._registry import RESOURCES

SCHEMA = json.loads(r"""
{
 "$defs": {
  "extension": {
   "additionalProperties": false,
   "properties": {
    "description": {
     "description": "What the extension adds, what it needs on a machine, and anything a person should know before trusting its publisher's signature.",
     "maxLength": 4000,
     "minLength": 1,
     "type": "string"
    },
    "homepage": {
     "description": "Where a person can read about it.",
     "maxLength": 300,
     "pattern": "^https://",
     "type": "string"
    },
    "id": {
     "description": "Must equal the directory's name inside the extensions directory. A tool, toolkit or extension id is a bare name: it is resolved against a local installation, never a path.",
     "pattern": "^[a-z][a-z0-9_]*$",
     "type": "string"
    },
    "license": {
     "description": "The licence the bundle's files are offered under.",
     "maxLength": 40,
     "minLength": 1,
     "type": "string"
    },
    "publisher": {
     "description": "Who says they wrote it. A display name only: the authority is the signing key and its fingerprint, which the installing machine's own configuration trusts.",
     "maxLength": 60,
     "minLength": 1,
     "type": "string"
    },
    "source": {
     "description": "Where the client downloads the signed archive. The client fetches it on the person's own network and verifies the signature against a locally trusted key; the appliance only relays this address in the catalog.",
     "maxLength": 300,
     "pattern": "^https://",
     "type": "string"
    },
    "summary": {
     "description": "One line under the heading, for a person deciding whether to install it.",
     "maxLength": 120,
     "minLength": 1,
     "type": "string"
    },
    "title": {
     "description": "The heading a person sees in the Extensions workspace card and the switcher entry for its workspace.",
     "maxLength": 40,
     "minLength": 1,
     "type": "string"
    },
    "version": {
     "description": "The extension's own version. A client and a server that hold different versions of the same extension do not advertise its tools to each other: the manifest digest in the handshake must match (D150).",
     "pattern": "^[0-9]+\\.[0-9]+\\.[0-9]+$",
     "type": "string"
    }
   },
   "required": [
    "id",
    "version",
    "title",
    "summary",
    "description",
    "publisher",
    "license"
   ],
   "type": "object"
  },
  "workspace": {
   "additionalProperties": false,
   "description": "A workspace the client adds to its switcher when the extension is installed on this computer, the extension is offered to the account, and its toolkit is enabled and granted. The client owns the rendering: the renderer names a client-side component that reads the extension's own data directory. No extension code runs in the page.",
   "properties": {
    "id": {
     "pattern": "^[a-z][a-z0-9_]*$",
     "type": "string"
    },
    "renderer": {
     "description": "The client-owned renderer that draws this workspace. The client ignores a renderer it does not know rather than running extension code.",
     "pattern": "^[a-z][a-z0-9_]*$",
     "type": "string"
    },
    "title": {
     "maxLength": 40,
     "minLength": 1,
     "type": "string"
    },
    "toolkit": {
     "description": "The toolkit whose enablement and grant gate the workspace. The name must be one the extension itself provides.",
     "pattern": "^[a-z][a-z0-9_]*$",
     "type": "string"
    }
   },
   "required": [
    "id",
    "title",
    "renderer",
    "toolkit"
   ],
   "type": "object"
  }
 },
 "$schema": "https://json-schema.org/draft/2020-12/schema",
 "additionalProperties": false,
 "description": "The parsed content of one extension.toml: what an installed extension declares about itself and the UI surface it offers (D150, D151, D157). An extension is a signed, locally installed bundle of toolkits, tool manifests, programs, task recipes and docs; it is installed by a person on each machine that will hold it (the server reads its manifests; a client runs its tools), and the server never delivers it. The bundle's files are hashed and the hash is signed; this document is one of the files. A workspace is a declarative view the client draws from the extension's own data directory through a client-owned renderer, not extension code in the page.",
 "properties": {
  "extension": {
   "$ref": "#/$defs/extension"
  },
  "workspace": {
   "$ref": "#/$defs/workspace"
  }
 },
 "required": [
  "extension"
 ],
 "title": "extension",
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
