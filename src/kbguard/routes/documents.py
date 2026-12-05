"""Document upload, list, download and delete. Stub: step 3 fills this in.

Planned routes: GET /documents, POST /documents, GET /documents/{id},
DELETE /documents/{id} (admin).
"""

from fastapi import APIRouter

router = APIRouter(tags=["documents"])
