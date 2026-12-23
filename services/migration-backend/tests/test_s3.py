import json

import boto3
import pytest
from moto import mock_aws

from app.cloudcopy import ProviderError
from app.connectors.s3 import S3


@pytest.fixture(autouse=True)
def _aws():
    with mock_aws():
        yield


def mk(prefix=""):
    c = boto3.client("s3", region_name="us-east-1")
    c.create_bucket(Bucket="test-bucket")
    tok = json.dumps({"bucket": "test-bucket", "prefix": prefix, "access_key": "a", "secret_key": "b", "token": "c", "region": "us-east-1"})
    return c, S3(tok, s3_client=c)


async def test_list_read_prefix_and_pagination():
    c, s = mk("in")
    for i in range(1005):
        c.put_object(Bucket="test-bucket", Key=f"in/d/{i:04}.txt", Body=b"x")
    c.put_object(Bucket="test-bucket", Key="out/other.txt", Body=b"nope")
    c.put_object(Bucket="test-bucket", Key="in/folder/", Body=b"")
    c.put_object(Bucket="test-bucket", Key="in/hello.txt", Body=b"hello world")
    files = [f async for f in s.list_files()]
    assert len(files) == 1006 and all(not f.path.startswith("in/") for f in files)
    assert next(f for f in files if f.path == "hello.txt").size == 11
    assert await s.read("hello.txt", 6, 5) == b"world"


async def test_small_upload_single_put():
    c, s = mk("dst")
    up = await s.start_upload("a/b.txt", 5)
    await s.put(up, 0, b"he")
    await s.put(up, 2, b"llo")
    done = await s.finish_upload(up)
    assert done.path == "a/b.txt" and c.get_object(Bucket="test-bucket", Key="dst/a/b.txt")["Body"].read() == b"hello"


async def test_large_upload_uses_multipart_and_matches():
    c, s = mk()
    data = bytes(range(256)) * 90000        # 23 MB
    up = await s.start_upload("big.bin", len(data))
    for i in range(0, len(data), 4_000_000):
        await s.put(up, i, data[i:i + 4_000_000])
    await s.finish_upload(up)
    assert c.get_object(Bucket="test-bucket", Key="big.bin")["Body"].read() == data


async def test_short_and_out_of_order_uploads_are_refused():
    _, s = mk()
    up = await s.start_upload("x", 10)
    await s.put(up, 0, b"abc")
    with pytest.raises(ProviderError, match="missing"):
        await s.finish_upload(up)
    with pytest.raises(ProviderError, match="order"):
        await s.put(await s.start_upload("y", 5), 3, b"z")


async def test_missing_bucket_is_a_clean_error():
    c = boto3.client("s3", region_name="us-east-1")
    s = S3(json.dumps({"bucket": "nope", "access_key": "a", "secret_key": "b", "token": "c", "region": "us-east-1"}), s3_client=c)
    with pytest.raises(ProviderError, match="NoSuchBucket"):
        [f async for f in s.list_files()]
