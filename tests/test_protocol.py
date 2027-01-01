"""Validate the published contracts offline, including frames sent by the Python node."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
import test_devices as client
from jsonschema import Draft7Validator, ValidationError
from referencing import Registry
from referencing.jsonschema import DRAFT7

from link_node import _protocol as rpc
from link_node import projects
from link_node.config import Agent, Config, Hub
from link_node.device_api import Session
from link_node.events import Event
from link_node.store import Store
from link_node.transport import TLSStream, accept, accept_attachment, request

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = ROOT / "protocol"
site = client.site


def load(path):
    return json.loads((PROTOCOL / path).read_text(encoding="utf-8"))


FILES = {p.as_uri(): load(p) for p in PROTOCOL.glob("*/v1/**/*.json")}
REGISTRY = Registry().with_resources((k, DRAFT7.create_resource(v)) for k, v in FILES.items())


class Contract:
    def __init__(self, side):
        self.uri = (PROTOCOL / side / "v1/openrpc.json").as_uri()
        self.doc = FILES[self.uri]
        self.methods = {m["name"]: m for m in self.doc["methods"]}
        self.envelopes = self.doc["x-envelopes"]["$ref"]

    def validate(self, schema, data):
        Draft7Validator({"$id": self.uri, "allOf": [schema]}, registry=REGISTRY).validate(data)

    def envelope(self, name, data):
        self.validate({"$ref": f"{self.envelopes}/{name}"}, data)

    def request(self, req):
        method = self.methods[req["method"]]
        notify = "result" not in method
        self.envelope("Notification" if notify else "Request", req)
        self.validate(
            {
                "type": "object",
                "properties": {p["name"]: p["schema"] for p in method["params"]},
                "required": [p["name"] for p in method["params"] if p["required"]],
                "additionalProperties": self.doc["x-additionalParams"],
            },
            req.get("params", {}),
        )
        return method

    def exchange(self, req, response=None):
        method = self.request(req)
        if "result" not in method:
            assert response is None
        else:
            self.envelope("Success", response)
            assert response["id"] == req["id"]
            self.validate(method["result"]["schema"], response["result"])

    def failure(self, response):
        self.envelope("Failure", response)
        assert response["error"] in self.doc["components"]["errors"].values()
        assert (response["id"] is None) == (response["error"]["code"] == -32600)


def test_protocol_files_and_generated_bindings():
    def references(value):
        if isinstance(value, dict):
            if "$ref" in value:
                yield value["$ref"]
            for child in value.values():
                yield from references(child)
        elif isinstance(value, list):
            for child in value:
                yield from references(child)

    for uri, doc in FILES.items():
        if "openrpc" in doc:
            assert doc["openrpc"] == "1.3.2"
            assert len({m["name"] for m in doc["methods"]}) == len(doc["methods"])
            for method in doc["methods"]:
                assert method["paramStructure"] == "by-name"
                assert len({p["name"] for p in method["params"]}) == len(method["params"])
                for field in method["params"] + ([method["result"]] if "result" in method else []):
                    Draft7Validator.check_schema(field["schema"])
        else:
            Draft7Validator.check_schema(doc)
        for ref in references(doc):
            REGISTRY.resolver(uri).lookup(ref)  # Even unused fragments must resolve locally.

    fields = load("common/v1/event.json")
    assert set(fields["properties"]) == set(fields["definitions"]["FieldName"]["enum"])
    assert set(fields["properties"]) == Event.model_fields.keys() - {"sender"}
    states = load("node/v1/schemas/messages.json")["definitions"]["TaskState"]
    assert set(rpc.TASK_STATES.values()) == set(states["enum"])
    assert set(rpc.TASK_STATES) == set(
        load("common/v1/types.json")["definitions"]["TaskStatus"]["enum"]
    )
    subprocess.run([sys.executable, ROOT / "scripts/generate_protocol.py", "--check"], check=True)


def test_device_progress_is_bounded_with_long_outputs_queue_and_diffs():
    entries = [
        ("user", "新" * 8192, {"entryId": "user"}),
        ("assistant", "结果" * 4096, {"phase": "final_answer"}),
        ("tool", "变更", {"live": True, "changes": [{"diff": "大" * 6000}] * 8}),
    ]
    queue = [{"text": "输入" * 3000, "origin": "native", "delivery": "queued"} for _ in range(8)]
    page = projects.progress("running", entries, queue=queue, queued=8, steerPending=1, steerPreview="提"*500)
    assert len(json.dumps(page, ensure_ascii=False).encode()) < rpc.LIMIT - 256
    assert len(page["messages"]) == 2 and len(page["live"]) == 1
    assert len(page["queue"]) == 8
    Contract("device").validate({"$ref": "schemas/development.json#/definitions/Progress"}, page)


def test_snapshot_schema_accepts_internal_owner_peer():
    contract = Contract("device")
    snapshot = {
        "name": "owner",
        "self": "east/owner",
        "human": True,
        "runner": None,
        "automatic": False,
        "peers": [
            {
                "address": "east/codex",
                "internal": True,
                "connected": True,
                "path": "local",
                "allowedIncomingTasks": [],
            }
        ],
        "rooms": [],
        "writable": True,
    }
    contract.validate({"$ref": "schemas/snapshot.json"}, snapshot)


@pytest.mark.parametrize("side", ["device", "node"])
def test_published_exchanges(side):
    contract = Contract(side)
    examples = load(f"examples/{side}-v1.json")
    assert examples["frames"].keys() == contract.doc["x-frames"].keys()
    for name, frame in examples["frames"].items():
        contract.validate(contract.doc["x-frames"][name], frame)
    seen = set()
    for pair in examples["exchanges"]:
        contract.exchange(pair["request"], pair["response"])
        seen.add(pair["request"]["method"])
    for notification in examples.get("notifications", []):
        contract.exchange(notification)
        seen.add(notification["method"])
    assert seen == contract.methods.keys()
    for error in examples["errors"]:
        contract.failure(error)
    codes = {e["code"] for e in contract.doc["components"]["errors"].values()}
    assert {e["error"]["code"] for e in examples["errors"]} == codes


def test_plaintext_relay_only_on_loopback():
    contract = Contract("device")
    ticket = load("examples/device-v1.json")["frames"]["invitation"]
    schema = contract.doc["x-frames"]["invitation"]
    for host in ["127.0.0.1:8765", "[::1]"]:
        contract.validate(schema, ticket | {"hub": f"ws://{host}/link"})
    with pytest.raises(ValidationError):
        contract.validate(schema, ticket | {"hub": "ws://relay.example/link"})


def test_node_round_trip(tmp_path, monkeypatch):
    examples = load("examples/node-v1.json")
    proof = examples["frames"]["pairingProof"]
    assert rpc.PairingProof.model_validate(proof).model_dump() == proof
    assert examples["frames"]["hello"] == {
        "version": rpc.HELLO_VERSION,
        "extension": rpc.NODE_PROFILE,
    }
    assert examples["frames"]["signal"]["method"] == rpc.DIRECT_ALPN
    cfg = Config(
        nodeId="west",
        agents={"bot": Agent(token="b" * 40, contacts={"east/robin": ["review"]})},
        hub=Hub(url="wss://relay.example/link", token="h" * 40),
    )
    store = Store(tmp_path / "store", cfg)
    monkeypatch.setattr("time.time", lambda: 1800000020)
    try:
        attachment = {
            "id": "att-1",
            "name": "hello.txt",
            "mime": "text/plain",
            "size": 3,
            "sha256": "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
        }
        store.attachments.stage("west/bot", attachment, 0, b"abc", complete=True)
        store.attachments.bind_outgoing("west/bot", "east/agent", [attachment], "att-event")
        for pair in examples["exchanges"]:
            packet = pair["request"]
            if packet["method"] == rpc.NODE_STATUS:
                Contract("node").exchange(packet, pair["response"])
                continue
            if packet["method"] == rpc.ATTACHMENT_READ:
                assert accept_attachment(store, "east", packet) == pair["response"]
                Contract("node").request(packet)
                continue
            data = packet["params"]["message"]["parts"][0]["data"].copy()
            data["sender"] = data.pop("from")
            del data["schema"]
            assert request(Event.model_validate(data)) == packet
            assert accept(store, "east", packet) == pair["response"]
            denied = accept(store, "other", packet)
            Contract("node").failure(denied)
            assert denied["id"] == packet["id"]
        page = store.read("west/bot", caseId="case-42")
        assert page["events"][0]["task"]["taskId"] == "t-2"
        Contract("device").validate({"$ref": "schemas/results.json#/definitions/Case"}, page)
    finally:
        store.db.close()


async def test_device_wire_contract(site, monkeypatch):
    monkeypatch.setattr("aioice.ice.get_host_addresses", lambda **_: ["127.0.0.1"])
    frames = []
    send = TLSStream.send

    async def record(channel, packet):
        frames.append(packet)
        await send(channel, packet)

    monkeypatch.setattr(TLSStream, "send", record)

    async def project(db, device, query):
        if isinstance(query, rpc.DevelopmentRead):
            return {"state": "idle", "messages": []}
        if isinstance(query, rpc.DevelopmentModels):
            return {"models": [{"id": "openai/gpt-6.1", "title": "GPT-6.1"}]}
        if isinstance(query, rpc.DevelopmentInterrupt):
            return {"state": "continued", "queued": 1}
        return {"state": "queued"}

    monkeypatch.setattr("link_node.projects.dispatch", project)

    async def catalog(self, query):
        if isinstance(query, (rpc.DevelopmentList, rpc.DevelopmentFolders)):
            return {"items": [], "more": False}
        return {"state": "opened", "share": "s1"}

    monkeypatch.setattr("link_node.catalog.Catalog.dispatch", catalog)
    contract = Contract("device")
    async with client.running(site) as (node, owner):
        await client.post(owner, "local", name="robin", other="bot")
        await client.post(owner, "contact", name="bot", address="east/robin", allowed=["review"])
        ticket, token, _ = await client.bind(site, node, owner, admin=True)
        contract.validate(contract.doc["x-frames"]["invitation"], ticket)
        async with client.attach(site, ticket, token, "phone") as channel:
            await client.call(
                channel, "admin.action", operation="local", data={"name": "robin", "other": "bot"}
            )
            await client.call(channel, "sync.snapshot")
            await client.call(channel, "events.subscribe")
            await client.call(channel, "system.snapshot")
            assert (await client.call(channel, "audit.list"))["result"]["entries"] is not None
            attachment = {
                "id": "device-att-1",
                "name": "hello.txt",
                "mime": "text/plain",
                "size": 3,
                "sha256": "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
                "offset": 0,
                "data": "YWJj",
                "complete": True,
            }
            await client.call(channel, "attachment.put", **attachment)
            read = await client.call(
                channel, "attachment.read", id=attachment["id"], offset=0, limit=3
            )
            assert read["result"]["data"] == "YWJj"
            await client.call(channel, "development.list", source="b1")
            await client.call(channel, "development.folders", source="b1")
            await client.call(channel, "development.open", source="b1", project="p1", session="n1")
            await client.call(
                channel,
                "development.create",
                source="b1",
                project="p1",
                text="test",
                clientRequestId="c1",
            )
            await client.call(channel, "development.read", share="s1")
            await client.call(channel, "development.models", share="s1")
            await client.call(
                channel, "development.send", share="s1", text="Run tests", clientRequestId="d1"
            )
            await client.call(channel, "development.interrupt", share="s1")
            await client.call(
                channel, "development.reply", share="s1", prompt="p1", decision="deny"
            )
            msg = {"to": "east/bot", "text": "hello", "clientRequestId": "m1"}
            await client.call(channel, "message.send", **msg)
            task = msg | {"capability": "review", "clientRequestId": "t1"}
            reply = await client.call(channel, "task.create", **task)
            page = await client.call(channel, "thread.list", peer="east/bot")
            (thread,) = page["result"]["threads"]
            assert thread["count"] == 2 and thread["threadId"] == reply["result"]["threadId"]
            await client.call(channel, "message.list", peer="east/bot", threadId=thread["threadId"])
            await client.call(channel, "message.sync", peer="east/bot")
            await client.call(channel, "case.get", caseId=reply["result"]["caseId"])
            snapshot = (await client.call(channel, "sync.snapshot"))["result"]
            bot = next(x for x in snapshot["admin"]["identities"] if x["name"] == "bot")
            work = bot["workSummary"]["item"]
            work_page = await client.call(channel, "work.list", agent="bot")
            assert work_page["result"]["items"][0]["eventId"] == work["eventId"]
            assert work["incoming"] and work["eventId"] == reply["result"]["eventId"]
            record = await client.call(channel, "case.get", caseId=work["caseId"], asIdentity="bot")
            assert record["result"]["events"][0]["eventId"] == work["eventId"]
            async with client.direct_device(site, ticket, channel) as direct:
                await client.call(direct, "events.subscribe")
                assert node.devices.direct
            await client.wait(lambda: not node.devices.direct)

        session = Session(node, {"owner": "robin", "writable": False})
        denied = {
            "InvalidRequest": {},
            "MethodNotFound": client.rpc("unknown"),
            "InvalidParams": client.rpc("sync.snapshot", sender="admin"),
            "ReadOnly": client.rpc("message.send", **msg),
        }
        for reason, packet in denied.items():
            failure = await session.reply(packet)
            contract.failure(failure)
            assert failure["id"] == packet.get("id")
            assert failure["error"] == contract.doc["components"]["errors"][reason]

    responses = {p["id"]: p for p in frames if "result" in p}
    requests = [p for p in frames if "method" in p]
    assert {p["method"] for p in requests} == contract.methods.keys()
    for packet in requests:
        contract.exchange(packet, responses.get(packet.get("id")))


@pytest.mark.parametrize(
    "method,model,params",
    [
        ("message.list", rpc.MessageList, {"peer": "#review", "limit": 51}),
        ("message.list", rpc.MessageList, {"peer": "west/bot", "before": 2**63}),
        ("case.get", rpc.CaseGet, {"caseId": "c", "cursor": -1}),
        (
            "task.create",
            rpc.TaskCreate,
            {"to": "#room", "text": "x", "clientRequestId": "t", "capability": "review"},
        ),
        (
            "message.send",
            rpc.MessageSend,
            {"to": "west/bot", "text": "x", "clientRequestId": "m", "sender": "west/root"},
        ),
    ],
)
def test_invalid_parameters_rejected_by_both(method, model, params):
    with pytest.raises(ValidationError):
        Contract("device").request(client.rpc(method, **params))
    with pytest.raises(ValueError):
        model.model_validate(params)


def test_event_variants_do_not_leak_local_fields():
    examples = load("examples/node-v1.json")
    task = examples["exchanges"][1]["request"]["params"]["message"]["parts"][0]["data"]
    node = Contract("node")
    schema = {"$ref": "schemas/event.json"}
    for invalid in (
        task | {"delivery": "received"},
        task | {"room": "team"},
        task | {"origin": "east/other"},
        task | {"kind": "message"},
        {k: v for k, v in task.items() if k != "expiresAt"},
    ):
        with pytest.raises(ValidationError):
            node.validate(schema, invalid)
    with pytest.raises(ValidationError):
        Contract("device").validate(schema, task)
    with pytest.raises(ValidationError):
        Contract("device").exchange(
            {"jsonrpc": "2.0", "method": "sync.changed", "params": {}, "id": "x"}
        )


def test_acp_controls_and_choices_match_the_device_contract():
    from link_node.project_adapters import _models

    device = Contract("device")
    models = _models([])
    device.validate({"$ref": "schemas/development.json#/definitions/Models"}, models)
    models = _models([
        {"id": "m", "type": "select", "category": "model", "currentValue": "one",
         "options": [{"value": "one", "name": "One"}, {"value": "two", "name": "Two"}]},
        {"id": "r", "type": "select", "category": "thought_level", "currentValue": "low",
         "options": [{"value": "low"}, {"value": "high"}]},
    ])
    device.validate({"$ref": "schemas/development.json#/definitions/Models"}, models)
    device.validate(
        {"$ref": "schemas/development.json#/definitions/Progress"},
        projects.progress("running", [], controls=["model", "effort", "interrupt"]),
    )
    for state in ("busy", "rejected", "accepted"):
        device.validate({"$ref": "schemas/development.json#/definitions/Receipt"}, {"state": state})
