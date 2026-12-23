"""Amazon S3 connector. UNVERIFIED against real AWS: tested only against moto (a simulated S3).

The credential string is JSON from cloudauth.credential: temporary keys from STS AssumeRole plus bucket and prefix. Nothing
long-lived is ever held. boto3 is blocking, so every call runs in a thread. Uploads use multipart (parts >= 5 MiB except the
last, which the copier's batch sizes satisfy; small files use one put). S3 reports an ETag and not SHA-256, so a scan needs
hash_missing=true, and an upload is checked by sending Content-MD5 on every piece so S3 rejects corrupted bytes.
"""
import asyncio
import base64
import hashlib
import json

from ..cloudcopy import ProviderError, QuotaExceeded, RemoteFile

MIN_PART = 5 * 1024 * 1024


def _wrap(fn):
    from botocore.exceptions import ClientError

    def run(*a, **k):
        try:
            return fn(*a, **k)
        except ClientError as e:
            code = e.response.get("Error", {}).get("Code", "")
            if code in ("SlowDown", "Throttling", "ThrottlingException", "RequestLimitExceeded"):
                raise QuotaExceeded(30)
            raise ProviderError(f"S3 error: {code or 'unknown'}")
    return run


class S3:
    name = "s3"

    def __init__(self, token: str, s3_client=None):
        cfg = json.loads(token)
        self.bucket, self.prefix = cfg["bucket"], (cfg.get("prefix") or "").strip("/")
        if s3_client is None:
            import boto3
            s3_client = boto3.client("s3", region_name=cfg.get("region"), aws_access_key_id=cfg["access_key"],
                                     aws_secret_access_key=cfg["secret_key"], aws_session_token=cfg["token"])
        self.s3 = s3_client
        self._up: dict[str, dict] = {}
        self._n = 0

    def _key(self, path: str) -> str:
        return f"{self.prefix}/{path}" if self.prefix else path

    def _rel(self, key: str) -> str:
        return key[len(self.prefix) + 1:] if self.prefix else key

    async def list_files(self):
        def page(token):
            kw = {"Bucket": self.bucket, "Prefix": self.prefix + "/" if self.prefix else ""}
            if token:
                kw["ContinuationToken"] = token
            return _wrap(self.s3.list_objects_v2)(**kw)
        token = None
        while True:
            r = await asyncio.to_thread(page, token)
            for o in r.get("Contents", []):
                if o["Key"].endswith("/"):
                    continue
                yield RemoteFile(self._rel(o["Key"]), int(o["Size"]), None, o["LastModified"].isoformat())
            if not r.get("IsTruncated"):
                return
            token = r["NextContinuationToken"]

    async def read(self, path: str, offset: int, length: int) -> bytes:
        def get():
            r = _wrap(self.s3.get_object)(Bucket=self.bucket, Key=self._key(path), Range=f"bytes={offset}-{offset + length - 1}")
            return r["Body"].read()
        return await asyncio.to_thread(get)

    async def start_upload(self, path: str, size: int) -> str:
        self._n += 1
        uid = f"s3-{self._n}"
        self._up[uid] = {"key": self._key(path), "size": size, "sent": 0, "buf": bytearray(), "mpu": None, "parts": []}
        return uid

    async def _flush(self, s: dict, final: bool):
        buf = bytes(s["buf"])
        if not buf and not (final and not s["parts"]):
            return
        md5 = base64.b64encode(hashlib.md5(buf).digest()).decode()
        if final and s["mpu"] is None:      # small file: one request
            await asyncio.to_thread(_wrap(self.s3.put_object), Bucket=self.bucket, Key=s["key"], Body=buf, ContentMD5=md5)
            s["buf"].clear()
            return
        if s["mpu"] is None:
            s["mpu"] = (await asyncio.to_thread(_wrap(self.s3.create_multipart_upload), Bucket=self.bucket, Key=s["key"]))["UploadId"]
        n = len(s["parts"]) + 1
        r = await asyncio.to_thread(_wrap(self.s3.upload_part), Bucket=self.bucket, Key=s["key"], UploadId=s["mpu"],
                                    PartNumber=n, Body=buf, ContentMD5=md5)
        s["parts"].append({"ETag": r["ETag"], "PartNumber": n})
        s["buf"].clear()

    async def put(self, upload_id: str, offset: int, data: bytes) -> None:
        s = self._up[upload_id]
        if offset != s["sent"]:
            raise ProviderError("out-of-order upload piece")
        s["buf"] += data
        s["sent"] += len(data)
        if len(s["buf"]) >= MIN_PART and s["sent"] < s["size"]:
            await self._flush(s, False)

    async def finish_upload(self, upload_id: str) -> RemoteFile:
        s = self._up.pop(upload_id)
        if s["sent"] != s["size"]:
            if s["mpu"]:
                await asyncio.to_thread(_wrap(self.s3.abort_multipart_upload), Bucket=self.bucket, Key=s["key"], UploadId=s["mpu"])
            raise ProviderError("upload is missing bytes")
        await self._flush(s, True)
        if s["mpu"]:
            await asyncio.to_thread(_wrap(self.s3.complete_multipart_upload), Bucket=self.bucket, Key=s["key"], UploadId=s["mpu"],
                                    MultipartUpload={"Parts": s["parts"]})
        head = await asyncio.to_thread(_wrap(self.s3.head_object), Bucket=self.bucket, Key=s["key"])
        if int(head["ContentLength"]) != s["size"]:
            raise ProviderError("S3 stored a different size than was sent")
        return RemoteFile(self._rel(s["key"]), s["size"], None)

    async def aclose(self):
        pass
