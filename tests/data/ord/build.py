"""Serialize the synthetic records of ``reactions.json`` with ORD's own package into
``records.json``, the form ``GET /api/reactions`` returns them in:

    uv run --no-project --with ord-schema==0.10.2 python tests/data/ord/build.py

Every record is invented for the tests, its numbers included; none is taken from the Open
Reaction Database, whose data is CC BY-SA 4.0 (ADR 0127). ``ord-schema`` writes the binary, so
that the reader in ``integrations/ord.py`` is tested against ORD's schema, not against itself.
"""

import base64
import json
from pathlib import Path

from google.protobuf.json_format import ParseDict
from ord_schema.proto import reaction_pb2

HERE = Path(__file__).parent

records = []
for reaction in json.loads((HERE / "reactions.json").read_text(encoding="utf-8")):
    message = ParseDict(reaction, reaction_pb2.Reaction())
    records.append(
        {
            "reaction_id": message.reaction_id,
            "dataset_id": "ord_dataset-00000000000000000000000000000000",
            "binpb": base64.b64encode(message.SerializeToString(deterministic=True)).decode(),
        }
    )
(HERE / "records.json").write_text(json.dumps(records, indent=2) + "\n", encoding="utf-8")
