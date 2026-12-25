from functools import lru_cache
from typing import Annotated

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from mangum import Mangum
from pydantic import BaseModel
from pymongo.errors import (
    ConnectionFailure,
    ExecutionTimeout,
    NetworkTimeout,
    OperationFailure,
    PyMongoError,
    ServerSelectionTimeoutError,
)
from src.config import Settings, get_settings
from src.db.mongodb import get_db
from src.security import generate_token, verify_password, verify_token
from src.services.s3 import get_image_urls

settings = get_settings()
is_dev = settings.environment.lower() == "development"
app = FastAPI(
    docs_url="/docs" if is_dev else None,
    redoc_url="/redoc" if is_dev else None,
    openapi_url="/openapi.json" if is_dev else None,
)
router = APIRouter(prefix="/api")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"]
)

class LoginRequest(BaseModel):
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class S3Image(BaseModel):
    key: str
    url: str


@router.get("/health", status_code=status.HTTP_200_OK)
def health_check() -> dict:
    return {"status": "healthy"}


@router.post("/login", status_code=status.HTTP_200_OK)
def authenticate(
    payload: LoginRequest,
    settings: Annotated[Settings, Depends(get_settings)]
) -> TokenResponse:
    if not verify_password(payload.password, settings):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Password is incorrect."
        )
    token = generate_token(settings)
    return TokenResponse(access_token=token)


@router.get("/wrapped", dependencies=[Depends(verify_token)])
def get_cached_wrapped_metrics() -> list[dict]:
    try:
        wrapped = get_wrapped_metrics()
    except (ExecutionTimeout, NetworkTimeout):
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Internal server query timed out."
        )
    except (ServerSelectionTimeoutError, ConnectionFailure):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Internal server is currently unavailable."
        )
    except OperationFailure:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Database operation failed."
        )
    except PyMongoError:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Internal database error occured."
        )
    except Exception:  # noqa: BLE001
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Internal server error occured."
        )
    if not wrapped:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No metrics found in wrapped."
        )
    return wrapped


@router.get(
    "/images",
    response_model=list[S3Image],
    dependencies=[Depends(verify_token)],
)
def get_s3_images(
    settings: Annotated[Settings, Depends(get_settings)],
) -> list[S3Image]:
    try:
        items = get_image_urls(
            bucket_name=settings.aws_s3_bucket,
            region_name=settings.aws_s3_region
        )
    except (ClientError, BotoCoreError):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to retrieve images from storage."
        )
    
    if not items:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No images found in storage."
        )
    return [S3Image(**item) for item in items]


@lru_cache(maxsize=1)
def get_wrapped_metrics() -> list[dict]:
    db = get_db()
    settings = get_settings()
    summary_collection = db[settings.mongodb_collection_summary]
    return list(summary_collection.find({}, {"_id": 0}))


app.include_router(router)
handler = Mangum(app, lifespan="off")

