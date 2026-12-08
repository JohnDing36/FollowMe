"""Framing for large READ results on the private local task pipe."""
from base64 import b64decode, b64encode
import json


FRAME_LIMIT = 2 * 1024 * 1024
READ_CHUNK_BYTES = 1024 * 1024
READ_MAX_CHUNKS = 32
READ_RESULT_LIMIT = READ_CHUNK_BYTES * READ_MAX_CHUNKS


def encode_read_chunks(body, request_id):
    count = (len(body) + READ_CHUNK_BYTES - 1) // READ_CHUNK_BYTES
    if not 2 <= count <= READ_MAX_CHUNKS:
        raise ValueError("Invalid READ response size")
    for index, start in enumerate(range(0, len(body), READ_CHUNK_BYTES)):
        data = b64encode(body[start:start + READ_CHUNK_BYTES]).decode("ascii")
        yield json.dumps({"request_id": request_id, "read_chunk": {
            "index": index, "count": count, "data": data}}, ensure_ascii=False)


def decode_read_chunks(first, read_next):
    if type(first["read_chunk"]) is not dict:
        raise ValueError("Invalid READ response chunk")
    count = first["read_chunk"].get("count")
    if type(count) is not int or not 2 <= count <= READ_MAX_CHUNKS:
        raise ValueError("Invalid READ response chunk count")
    body = bytearray()
    for index in range(count):
        frame = first if index == 0 else read_next()
        if set(frame) != {"request_id", "read_chunk"}:
            raise ValueError("Invalid READ response chunk")
        part = frame["read_chunk"]
        if (type(part) is not dict or set(part) != {"index", "count", "data"}
                or type(part["index"]) is not int or part["index"] != index
                or type(part["count"]) is not int or part["count"] != count
                or type(part["data"]) is not str):
            raise ValueError("Invalid READ response chunk sequence")
        data = b64decode(part["data"], validate=True)
        if (not 0 < len(data) <= READ_CHUNK_BYTES
                or (index < count - 1 and len(data) != READ_CHUNK_BYTES)):
            raise ValueError("Invalid READ response chunk length")
        body.extend(data)
    return json.loads(body)
