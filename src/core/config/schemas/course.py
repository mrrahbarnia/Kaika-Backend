from pydantic import Field
from pydantic_settings import BaseSettings


class Course(BaseSettings):
    S3_ENDPOINT_URL: str | None = None
    S3_REGION: str = "us-east-1"
    S3_BUCKET: str = "kaika-course"
    S3_ACCESS_KEY: str | None = None
    S3_SECRET_KEY: str | None = None
    S3_USE_SSL: bool = True
    S3_FORCE_PATH_STYLE: bool = False
    MAX_PDF_BYTES: int = Field(default=25 * 1024 * 1024, gt=0)
