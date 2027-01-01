"""Claim helpers shared by the organizer claim routers."""

from fastapi import HTTPException

from app.claims.lifecycle import ClaimError


def claim_http_error(exc: ClaimError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.http_detail)
