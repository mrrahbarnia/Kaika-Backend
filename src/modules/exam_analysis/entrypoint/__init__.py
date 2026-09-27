from .api.v1 import (
    router as v1_exam_analysis_router,
)
from .api.v1 import (
    unversioned_router as exam_analysis_router,
)

__all__ = [
    "exam_analysis_router",
    "v1_exam_analysis_router",
]
