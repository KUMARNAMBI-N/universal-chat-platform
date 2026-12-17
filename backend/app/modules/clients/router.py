"""Module 5 Client Management Core Router."""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import AuthenticatedPrincipal, require_permissions
from app.infrastructure.database import get_db_session
from app.modules.clients.operations_router import router as operations_router
from app.modules.clients.schemas import (
    ClientAccountTeamAddRequest,
    ClientAccountTeamResponse,
    ClientAddressCreateRequest,
    ClientAddressResponse,
    ClientContactCreateRequest,
    ClientContactResponse,
    ClientContactUpdateRequest,
    ClientConvertFromCRMRequest,
    ClientCreateRequest,
    ClientIdentifierCreateRequest,
    ClientIdentifierResponse,
    ClientLifecycleTransitionRequest,
    ClientMergeRequest,
    ClientOwnershipTransferRequest,
    ClientResponse,
    ClientUpdateRequest,
)
from app.modules.clients.service import ClientMasterService
from app.shared.schemas import APIResponse, PaginatedResponse, ResponseMeta, make_pagination_meta

router = APIRouter(prefix="/clients", tags=["Internal ERP — Client Management"])
router.include_router(operations_router)


def _meta(request: Request) -> ResponseMeta:
    return ResponseMeta(request_id=getattr(request.state, "request_id", None))


@router.post("", response_model=APIResponse[ClientResponse], status_code=status.HTTP_201_CREATED)
async def create_client(
    payload: ClientCreateRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("clients:create"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ClientResponse]:
    client = await ClientMasterService(session).create_client(payload, actor_id=principal.user_id)
    await session.commit()
    return APIResponse(data=ClientResponse.model_validate(client), meta=_meta(request))


@router.post(
    "/convert-from-crm",
    response_model=APIResponse[ClientResponse],
    status_code=status.HTTP_201_CREATED,
)
async def convert_client_from_crm(
    payload: ClientConvertFromCRMRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("clients:create"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ClientResponse]:
    client = await ClientMasterService(session).convert_from_crm(
        payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=ClientResponse.model_validate(client), meta=_meta(request))


@router.post("/merge", response_model=APIResponse[ClientResponse])
async def merge_clients(
    payload: ClientMergeRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("clients:merge"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ClientResponse]:
    client = await ClientMasterService(session).merge_clients(payload, actor_id=principal.user_id)
    await session.commit()
    await session.refresh(client)
    return APIResponse(data=ClientResponse.model_validate(client), meta=_meta(request))


@router.get("", response_model=PaginatedResponse[ClientResponse])
async def list_clients(
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("clients:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    company_id: Annotated[UUID, Query()],
    q: Annotated[str | None, Query()] = None,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    industry: Annotated[str | None, Query()] = None,
    country: Annotated[str | None, Query()] = None,
    owner_employee_id: Annotated[UUID | None, Query()] = None,
    service_item_code: Annotated[str | None, Query()] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> PaginatedResponse[ClientResponse]:
    rows, total = await ClientMasterService(session).list_clients(
        company_id=company_id,
        q=q,
        status=status_filter,
        industry=industry,
        country=country,
        owner_employee_id=owner_employee_id,
        service_item_code=service_item_code,
        page=page,
        page_size=page_size,
    )
    return PaginatedResponse(
        data=[ClientResponse.model_validate(r) for r in rows],
        pagination=make_pagination_meta(page=page, page_size=page_size, total_items=total),
        meta=_meta(request),
    )


@router.get("/{client_id}", response_model=APIResponse[ClientResponse])
async def get_client(
    client_id: UUID,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("clients:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ClientResponse]:
    client = await ClientMasterService(session).get_client(client_id)
    return APIResponse(data=ClientResponse.model_validate(client), meta=_meta(request))


@router.patch("/{client_id}", response_model=APIResponse[ClientResponse])
async def update_client(
    client_id: UUID,
    payload: ClientUpdateRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("clients:update"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ClientResponse]:
    client = await ClientMasterService(session).update_client(
        client_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    await session.refresh(client)
    return APIResponse(data=ClientResponse.model_validate(client), meta=_meta(request))


@router.post("/{client_id}/lifecycle", response_model=APIResponse[ClientResponse])
async def transition_client_lifecycle(
    client_id: UUID,
    payload: ClientLifecycleTransitionRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("clients:activate"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ClientResponse]:
    client = await ClientMasterService(session).transition_lifecycle(
        client_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    await session.refresh(client)
    return APIResponse(data=ClientResponse.model_validate(client), meta=_meta(request))


@router.post("/{client_id}/ownership", response_model=APIResponse[ClientResponse])
async def transfer_client_ownership(
    client_id: UUID,
    payload: ClientOwnershipTransferRequest,
    request: Request,
    principal: Annotated[AuthenticatedPrincipal, Depends(require_permissions("clients:assign"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ClientResponse]:
    client = await ClientMasterService(session).transfer_ownership(
        client_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    await session.refresh(client)
    return APIResponse(data=ClientResponse.model_validate(client), meta=_meta(request))


@router.post(
    "/{client_id}/identifiers",
    response_model=APIResponse[ClientIdentifierResponse],
    status_code=status.HTTP_201_CREATED,
)
async def add_client_identifier(
    client_id: UUID,
    payload: ClientIdentifierCreateRequest,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("clients:update"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ClientIdentifierResponse]:
    ident = await ClientMasterService(session).add_identifier(client_id, payload)
    await session.commit()
    return APIResponse(data=ClientIdentifierResponse.model_validate(ident), meta=_meta(request))


@router.post(
    "/{client_id}/addresses",
    response_model=APIResponse[ClientAddressResponse],
    status_code=status.HTTP_201_CREATED,
)
async def add_client_address(
    client_id: UUID,
    payload: ClientAddressCreateRequest,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("clients:update"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ClientAddressResponse]:
    addr = await ClientMasterService(session).add_address(client_id, payload)
    await session.commit()
    return APIResponse(data=ClientAddressResponse.model_validate(addr), meta=_meta(request))


@router.post(
    "/{client_id}/team",
    response_model=APIResponse[ClientAccountTeamResponse],
    status_code=status.HTTP_201_CREATED,
)
async def add_client_team_member(
    client_id: UUID,
    payload: ClientAccountTeamAddRequest,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("clients:assign"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ClientAccountTeamResponse]:
    member = await ClientMasterService(session).add_team_member(client_id, payload)
    await session.commit()
    return APIResponse(data=ClientAccountTeamResponse.model_validate(member), meta=_meta(request))


@router.get("/{client_id}/hierarchy", response_model=APIResponse[dict[str, Any]])
async def get_client_hierarchy(
    client_id: UUID,
    request: Request,
    _: Annotated[AuthenticatedPrincipal, Depends(require_permissions("clients:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[dict[str, Any]]:
    tree = await ClientMasterService(session).get_hierarchy_tree(client_id)
    return APIResponse(data=tree, meta=_meta(request))


@router.post(
    "/{client_id}/contacts",
    response_model=APIResponse[ClientContactResponse],
    status_code=status.HTTP_201_CREATED,
)
async def add_client_contact(
    client_id: UUID,
    payload: ClientContactCreateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("clients:contacts:write"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ClientContactResponse]:
    contact = await ClientMasterService(session).add_contact(
        client_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    return APIResponse(data=ClientContactResponse.model_validate(contact), meta=_meta(request))


@router.patch(
    "/{client_id}/contacts/{contact_id}", response_model=APIResponse[ClientContactResponse]
)
async def update_client_contact(
    client_id: UUID,
    contact_id: UUID,
    payload: ClientContactUpdateRequest,
    request: Request,
    principal: Annotated[
        AuthenticatedPrincipal, Depends(require_permissions("clients:contacts:write"))
    ],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> APIResponse[ClientContactResponse]:
    contact = await ClientMasterService(session).update_contact(
        client_id, contact_id, payload, actor_id=principal.user_id
    )
    await session.commit()
    await session.refresh(contact)
    return APIResponse(data=ClientContactResponse.model_validate(contact), meta=_meta(request))
