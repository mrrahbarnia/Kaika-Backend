---
trigger: always_on
---

### OpenAPI and endpoint documentation

- Every new or changed endpoint must leave Swagger/OpenAPI complete in the same implementation. Define the successful `response_model`, actual success `status_code`, `response_description`, and every expected error response explicitly on the entrypoint route.
- Declare `status_code` explicitly on every route, including ordinary `200 OK` operations; never rely on FastAPI's implicit success default. The declared code and `response_description` must produce the matching documented success entry in OpenAPI `responses`.
- Document authentication failures, authorization failures, request-validation failures, not-found cases, conflicts, rate limits, dependency unavailability, conditional responses, and any other outcome the endpoint can intentionally return. Each documented status must match the entrypoint's real exception mapping and response body; do not advertise impossible responses.
- Error entries must declare the concrete transport error schema. Document bodyless responses and meaningful response headers, such as `ETag`, when applicable.
- Add `Field` descriptions or model documentation to request and response DTOs only where frontend consumers need non-obvious semantics, such as opaque cursors, conditional nullability, units, visibility rules, token transport, or stable UI keys. Avoid descriptions that merely repeat the field name or type.
- Before considering endpoint work complete, generate the OpenAPI schema and verify every affected operation exposes all success and error statuses with accurate descriptions and schemas.

### FastAPI route and decorator invariants

- Every route declared via `@router.<method>` (`get`, `post`, `put`, `patch`, `delete`) must explicitly declare all five of the following parameters on its decorator:
  1. `status_code`: Use Starlette / FastAPI constants from `status.HTTP_...` (e.g. `status.HTTP_200_OK`, `status.HTTP_201_CREATED`). Never rely on FastAPI's implicit default status code.
  2. `response_description`: A clear, concise sentence describing the successful outcome (e.g. `"Exam period window deleted."`).
  3. `response_model`: The response envelope type (e.g. `HTTPResponse[T]` or `HTTPResponse[None]`).
  4. `summary`: A concise human-readable summary of the operation.
  5. `responses`: The dictionary of documented error responses via `documented_errors(...)`.
- Even for `DELETE` operations and operations returning `HTTPResponse[None]`, always specify `status_code=status.HTTP_200_OK` and `response_description="<Resource> deleted."` (or appropriate past-tense message).
- Never implement or modify a route without verifying all required attributes are explicitly declared on the route decorator.
- If a route handler declares a parameter solely for dependency injection or side effects (such as authentication or permission checks via `Depends(...)`) and its value is not referenced within the handler body, name the parameter `_` (e.g. `_: Annotated[TokenIdentity, Depends(get_token_payload)]`). Keep its full type annotation and dependency declaration intact.
