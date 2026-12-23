from collections.abc import Mapping, Sequence
from typing import Any

from fastapi.responses import JSONResponse
from pydantic import BaseModel

from abi_batch_document_processor.services.exceptions import Issue


class ErrorIssue(BaseModel):
    model_config = {"from_attributes": True}

    code: str
    message: str
    claim_index: int | None = None
    field: str | None = None


class ErrorResponse(BaseModel):
    code: str
    message: str
    errors: list[ErrorIssue]


def error_response(
    status_code: int,
    code: str,
    message: str,
    issues: Sequence[Issue] = (),
    *,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    error = ErrorResponse(
        code=code,
        message=message,
        errors=[ErrorIssue.model_validate(issue) for issue in issues],
    )
    return JSONResponse(
        error.model_dump(exclude_none=True), status_code=status_code, headers=headers
    )


def error_responses(descriptions: Mapping[int, str]) -> dict[int | str, dict[str, Any]]:
    return {
        status: {"model": ErrorResponse, "description": description}
        for status, description in descriptions.items()
    }
