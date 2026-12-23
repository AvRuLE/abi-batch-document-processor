from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from abi_batch_document_processor.api.dependencies import BATCHES_PATH
from abi_batch_document_processor.api.exception_handlers import (
    register_exception_handlers,
)
from abi_batch_document_processor.services.exceptions import BatchError


async def test_batch_error_handler_applies_to_new_subclasses() -> None:
    class BatchConflict(BatchError):
        code = "BATCH_CONFLICT"
        message = "Retry with a different batch."

    app = FastAPI()
    register_exception_handlers(app)

    @app.post(BATCHES_PATH)
    async def submit_batch() -> None:
        raise BatchConflict()

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(BATCHES_PATH)

    assert response.status_code == 409
    assert response.json() == {
        "code": BatchConflict.code,
        "message": BatchConflict.message,
        "errors": [],
    }
