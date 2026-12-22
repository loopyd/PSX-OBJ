# cython: language_level=3
from libc.stdint cimport uint8_t, uint32_t
from libc.stdlib cimport calloc, free
from cpython.bytes cimport PyBytes_AS_STRING
from cpython.bytearray cimport PyByteArray_AS_STRING

cdef extern from "bof3objects.h" nogil:
    ctypedef struct bof3objects_bytes:
        const uint8_t *data
        size_t length
    ctypedef struct bof3objects_input:
        uint32_t kind
        bof3objects_bytes name
        bof3objects_bytes bytes
    ctypedef struct bof3objects_output:
        uint8_t *data
        size_t capacity
        size_t required
        char name[256]
    ctypedef struct bof3objects_request:
        uint32_t abi
        uint32_t phase
        size_t input_size
        size_t output_size
        const bof3objects_input *inputs
        size_t count
        bof3objects_output *outputs
        size_t capacity
        bof3objects_bytes query
    ctypedef struct bof3objects_result:
        uint32_t status
        size_t count
        char message[512]
    uint32_t bof3objects_abi_version()
    bof3objects_result bof3objects_index(bof3objects_request)
    bof3objects_result bof3objects_query(bof3objects_request)
    bof3objects_result bof3objects_export(bof3objects_request)
    bof3objects_result bof3objects_import(bof3objects_request)
    bof3objects_result bof3objects_verify(bof3objects_request)

ctypedef bof3objects_result (*Operation)(bof3objects_request) noexcept nogil

def abi_version():
    return bof3objects_abi_version()

cdef bof3objects_bytes view(bytes value):
    cdef bof3objects_bytes buf
    buf.data = <const uint8_t *>PyBytes_AS_STRING(value)
    buf.length = len(value)
    return buf

cdef void check(bof3objects_result result) except *:
    if result.status:
        raise ValueError(result.status, (<bytes>result.message).decode("utf8", "replace"))

def request(str operation, items, bytes query=b"", *, size_t budget=268435456):
    cdef Operation run
    cdef bof3objects_request r
    cdef bof3objects_result status
    cdef bof3objects_input *inputs = NULL
    cdef bof3objects_output *outputs = NULL
    cdef size_t i, remaining
    cdef bytes name, data
    cdef bytearray buf
    if bof3objects_abi_version() != 1:
        raise RuntimeError("Expected BOF3 ABI 1")
    if operation == "index":
        run = bof3objects_index
    elif operation == "query":
        run = bof3objects_query
    elif operation == "export":
        run = bof3objects_export
    elif operation == "import":
        run = bof3objects_import
    elif operation == "verify":
        run = bof3objects_verify
    else:
        raise ValueError("Unknown object operation")
    pinned = []
    for kind, key, data in items:
        if len(pinned) >= 4096 or not isinstance(key, str) or type(data) is not bytes:
            raise ValueError("Expected up to 4096 named immutable inputs")
        pinned.append((kind, key.encode("utf8"), data))
    if not pinned or query is None:
        raise ValueError("Expected sources and query bytes")
    inputs = <bof3objects_input *>calloc(len(pinned), sizeof(bof3objects_input))
    if inputs == NULL:
        raise MemoryError()
    try:
        for i, (kind, name, data) in enumerate(pinned):
            inputs[i].kind = kind
            inputs[i].name = view(name)
            inputs[i].bytes = view(data)
        r.abi = 1
        r.input_size = sizeof(bof3objects_input)
        r.output_size = sizeof(bof3objects_output)
        r.inputs = inputs
        r.count = len(pinned)
        r.query = view(query)
        for attempt in range(2):
            r.phase = 0
            r.outputs = NULL
            r.capacity = 0
            with nogil:
                status = run(r)
            check(status)
            if not 0 < status.count <= 4096:
                raise ValueError("Unexpected result count")
            r.capacity = status.count
            outputs = <bof3objects_output *>calloc(r.capacity, sizeof(bof3objects_output))
            if outputs == NULL:
                raise MemoryError()
            r.outputs = outputs
            r.phase = 1
            with nogil:
                status = run(r)
            check(status)
            if status.count != r.capacity:
                raise ValueError("Unstable descriptor count")
            buffers = []
            remaining = budget
            for i in range(r.capacity):
                if outputs[i].required > remaining:
                    raise MemoryError("BOF3 result exceeds allocation budget")
                remaining -= outputs[i].required
                buf = bytearray(outputs[i].required)
                buffers.append(buf)
                outputs[i].capacity = len(buf)
                outputs[i].data = <uint8_t *>PyByteArray_AS_STRING(buf)
            r.phase = 2
            with nogil:
                status = run(r)
            if status.status == 6 and attempt == 0:
                free(outputs)
                outputs = NULL
                buffers.clear()
                continue
            if operation != "verify" or status.status != 7:
                check(status)
            if status.count != r.capacity:
                raise ValueError("Unstable output count")
            result = {}
            for i in range(r.capacity):
                key = (<bytes>outputs[i].name).decode("utf8")
                if key in result or outputs[i].required != len(buffers[i]):
                    raise ValueError("Unstable output descriptor")
                result[key] = bytes(buffers[i])
            return result
    finally:
        free(outputs)
        free(inputs)
