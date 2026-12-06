from app import storage


def test_storage_roundtrip():
    storage.ensure_bucket()
    key = storage.original_key("f" * 64)
    assert key == "documents/" + "f" * 64 + "/original"
    storage.put_bytes(key, b"hello", "application/pdf")
    assert storage.get_bytes(key) == b"hello"


def test_page_image_key():
    assert storage.page_image_key("ab", 3) == "documents/ab/pages/3.png"
