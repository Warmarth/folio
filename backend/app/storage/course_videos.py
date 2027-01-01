"""Course videos, in a private Cloudflare R2 bucket of their own.

Videos go straight between the browser and R2, so they never pass through this server. Folio only
signs short-lived links. Uses the same R2 keys as the profile photos, plus COURSES_BUCKET_NAME. That
bucket must stay private: with a public address, anyone could watch without paying.
"""
import os

import boto3
from botocore.client import Config
from botocore.exceptions import BotoCoreError, ClientError

VIDEO_TYPES = {"video/mp4": "mp4", "video/webm": "webm"}   # what every current browser can play
UPLOAD_SECONDS = 6 * 3600   # a big video on a slow line
WATCH_SECONDS = 4 * 3600

StorageError = (BotoCoreError, ClientError)


def _settings():
    return [os.getenv(name, "").strip() for name in
            ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "COURSES_BUCKET_NAME")]


def is_configured():
    return all(_settings())


def _client():
    account, key, secret, bucket = _settings()
    return bucket, boto3.client(
        "s3",
        endpoint_url=os.getenv("R2_URL") or f"https://{account}.r2.cloudflarestorage.com",
        aws_access_key_id=key,
        aws_secret_access_key=secret,
        region_name="auto",
        # Newer boto3 versions add checksums that a browser's plain upload does not send.
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}, connect_timeout=10, read_timeout=20,
                      request_checksum_calculation="when_required", response_checksum_validation="when_required"),
    )


def upload_link(key, kind, size):
    """Works for a file of exactly this type and size."""
    bucket, client = _client()
    return client.generate_presigned_url("put_object", ExpiresIn=UPLOAD_SECONDS, Params={
        "Bucket": bucket, "Key": key, "ContentType": kind, "ContentLength": size})


def watch_link(key):
    bucket, client = _client()
    return client.generate_presigned_url("get_object", ExpiresIn=WATCH_SECONDS, Params={"Bucket": bucket, "Key": key})


def stored_size(key):
    """The size in bytes, or None if the video is not there."""
    bucket, client = _client()
    try:
        return client.head_object(Bucket=bucket, Key=key)["ContentLength"]
    except ClientError as err:
        if err.response["ResponseMetadata"]["HTTPStatusCode"] == 404:
            return None
        raise


def delete(key):
    bucket, client = _client()
    client.delete_object(Bucket=bucket, Key=key)
