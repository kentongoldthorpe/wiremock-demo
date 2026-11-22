import pytest

from pydantic import ValidationError

from envelope_demo import envelope

def test_request_operation_payload():
    f2s = envelope.Front2Server(operation="job", payload={"job_id": 7})
    assert f2s.operation == "job"
    assert f2s.payload == {"job_id": 7}

def test_missing_operation():
    with pytest.raises(ValidationError) as excinfo:
        f2s = envelope.Front2Server(payload={"job_id": 7})

def test_missing_payload():
    with pytest.raises(ValidationError) as excinfo:
        f2s = envelope.Front2Server(operation="job")
