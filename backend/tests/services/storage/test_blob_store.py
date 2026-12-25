# -*- coding: utf-8 -*-
"""内容寻址 blob 存储判据（#4081）。

覆盖：Local/R2 同一内容只写一次、get/head/delete/presign 四操作、
大文件流式哈希不整体读入内存、生产 R2 配置缺失 fail-loud。
"""

import hashlib
import io

import pytest

from app.services.storage import (
    CHUNK_SIZE,
    DEFAULT_PRESIGN_SECONDS,
    MAX_PRESIGN_SECONDS,
    blob_key,
    get_blob_store,
    stream_sha256,
)
from app.services.storage.local_blob_store import LocalBlobStore
from app.services.storage.r2_blob_store import R2BlobStore

CONTENT = b'fundmate research material \xe6\x8a\x95\xe5\x91\xbc' * 10
SHA256 = hashlib.sha256(CONTENT).hexdigest()


class FakeClientError(Exception):
    def __init__(self, status: int):
        super().__init__(f'client error {status}')
        self.response = {'Error': {'Code': str(status)}, 'ResponseMetadata': {'HTTPStatusCode': status}}


class FakeS3Client:
    def __init__(self):
        self.objects = {}
        self.put_calls = []
        self.presign_calls = []

    def head_object(self, Bucket, Key):
        if Key not in self.objects:
            raise FakeClientError(404)
        body, content_type = self.objects[Key]
        return {'ContentLength': len(body), 'ContentType': content_type}

    def put_object(self, Bucket, Key, Body, ContentType):
        self.put_calls.append((Bucket, Key, ContentType))
        self.objects[Key] = (Body.read(), ContentType)

    def get_object(self, Bucket, Key):
        if Key not in self.objects:
            raise FakeClientError(404)
        return {'Body': io.BytesIO(self.objects[Key][0])}

    def delete_object(self, Bucket, Key):
        self.objects.pop(Key, None)

    def generate_presigned_url(self, operation, Params, ExpiresIn):
        self.presign_calls.append((operation, dict(Params), ExpiresIn))
        return f'https://r2.example/{Params["Bucket"]}/{Params["Key"]}?X-Amz-Expires={ExpiresIn}'


class SizedStream:
    """每次 read 最多返回 chunk 字节，并记录调用参数，用来证明分块流式读取。"""

    def __init__(self, data: bytes, chunk: int = 65536):
        self.data = data
        self.chunk = chunk
        self.pos = 0
        self.read_sizes = []

    def read(self, size=-1):
        self.read_sizes.append(size)
        if size < 0:
            size = self.chunk
        out = self.data[self.pos : self.pos + min(size, self.chunk)]
        self.pos += len(out)
        return out


class TestDedupAndCrud:
    def test_local_put_once_get_head_delete_presign(self, tmp_path):
        store = LocalBlobStore(tmp_path)
        put_calls = []
        original_put = store._put_raw

        def spy_put(key, tmp_file, *, content_type):
            put_calls.append(key)
            return original_put(key, tmp_file, content_type=content_type)

        store._put_raw = spy_put

        first = store.put_stream(io.BytesIO(CONTENT), content_type='application/pdf')
        second = store.put_stream(io.BytesIO(CONTENT), content_type='application/pdf')

        assert first.sha256 == SHA256 == second.sha256
        assert first.stored is True and second.stored is False
        assert first.key == blob_key(SHA256) == f'blobs/{SHA256}'
        assert put_calls == [first.key]
        assert len(list((tmp_path / 'blobs').iterdir())) == 2  # blob + .meta

        meta = store.head(SHA256)
        assert meta is not None and meta.size == len(CONTENT) and meta.content_type == 'application/pdf'
        with store.get_stream(SHA256) as fh:
            assert fh.read() == CONTENT
        assert store.head('0' * 64) is None

        url = store.presign_get(SHA256)
        assert url.startswith('local://blobs/') and 'expires=' in url
        assert str(tmp_path) not in url
        with pytest.raises(ValueError):
            store.presign_get(SHA256, expires_in=MAX_PRESIGN_SECONDS + 1)

        assert store.delete(SHA256) is True
        assert store.delete(SHA256) is False
        assert store.head(SHA256) is None
        with pytest.raises(FileNotFoundError):
            store.get_stream(SHA256)

    def test_r2_put_once_get_head_delete_presign(self):
        client = FakeS3Client()
        store = R2BlobStore(client, bucket='fundmate-blobs', account_id='acct')

        first = store.put_stream(io.BytesIO(CONTENT), content_type='text/markdown')
        second = store.put_stream(io.BytesIO(CONTENT), content_type='text/markdown')

        assert first.sha256 == SHA256 == second.sha256
        assert first.stored is True and second.stored is False
        assert len(client.put_calls) == 1
        assert client.put_calls == [('fundmate-blobs', f'blobs/{SHA256}', 'text/markdown')]

        meta = store.head(SHA256)
        assert meta is not None and meta.size == len(CONTENT) and meta.content_type == 'text/markdown'
        assert store.get_stream(SHA256).read() == CONTENT

        url = store.presign_get(SHA256, expires_in=DEFAULT_PRESIGN_SECONDS)
        assert f'X-Amz-Expires={DEFAULT_PRESIGN_SECONDS}' in url
        assert client.presign_calls == [
            ('get_object', {'Bucket': 'fundmate-blobs', 'Key': f'blobs/{SHA256}'}, DEFAULT_PRESIGN_SECONDS)
        ]
        with pytest.raises(ValueError):
            store.presign_get(SHA256, expires_in=MAX_PRESIGN_SECONDS + 1)

        assert store.delete(SHA256) is True
        assert store.delete(SHA256) is False
        with pytest.raises(FileNotFoundError):
            store.get_stream(SHA256)


class TestStreamingAndFactory:
    def test_streaming_hash_reads_in_bounded_chunks(self):
        data = b'x' * (CHUNK_SIZE * 2 + 12345)
        stream = SizedStream(data)
        sha256, size = stream_sha256(stream)
        assert sha256 == hashlib.sha256(data).hexdigest()
        assert size == len(data)
        assert all(0 < n <= CHUNK_SIZE for n in stream.read_sizes)
        assert len(stream.read_sizes) >= 3

    def test_blob_key_rejects_non_sha256(self):
        with pytest.raises(ValueError):
            blob_key('../secret')
        with pytest.raises(ValueError):
            blob_key('ABCDEF')

    def test_factory_fails_loud_when_r2_env_missing(self, monkeypatch):
        monkeypatch.setenv('BLOB_STORE_BACKEND', 'r2')
        for name in ('R2_BUCKET', 'R2_ACCOUNT_ID', 'R2_ACCESS_KEY_ID', 'R2_SECRET_ACCESS_KEY'):
            monkeypatch.delenv(name, raising=False)
        with pytest.raises(RuntimeError, match='R2 存储配置缺失'):
            get_blob_store()

    def test_factory_rejects_unknown_backend(self, monkeypatch):
        monkeypatch.setenv('BLOB_STORE_BACKEND', 'ftp')
        with pytest.raises(RuntimeError, match='不支持的 BLOB_STORE_BACKEND'):
            get_blob_store()
